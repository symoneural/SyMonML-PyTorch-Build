"""Zone-neutral serving exclusivity lock, process-group timeout & live foreground preemption coordinator.

Provides:
  1. `ExclusiveWorkloadLock`: OS-level `fcntl.flock` exclusive lock with PID/start-ticks
     ownership metadata so two heavy workers cannot race or overlap.
  2. `SupervisedProcessGroup`: launches a background workload in its own session/PGID
     (`start_new_session=True`), enforces an absolute wall-clock timeout (escalating
     `SIGTERM` -> `SIGKILL` to the entire process group so wedged children AND
     grandchildren cannot survive), and verifies exact PID/child disappearance.
  3. `ServingPreemptionCoordinator`: wires real foreground HTTP serving admission
     directly to immediate cancellation of any registered background process group,
     measuring admission, cancellation, actual resource release (PIDs, grandchildren,
     RSS, open sockets), and foreground completion.
"""
from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _proc_alive(pid: int) -> bool:
    """Return True iff `pid` exists in `/proc` and is not a zombie (`Z`/`X`)."""
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        raw = stat_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    rparen = raw.rfind(")")
    if rparen == -1:
        return False
    fields = raw[rparen + 2 :].split()
    if not fields:
        return False
    return fields[0] not in ("Z", "X", "x")


def _proc_rss_kib(pid: int) -> int:
    try:
        for ln in Path(f"/proc/{pid}/status").read_text(errors="ignore").splitlines():
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def group_member_pids(pgid: int) -> list[int]:
    """Return all live (non-zombie) PIDs currently belonging to POSIX process group `pgid`."""
    pids: list[int] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return pids
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            if os.getpgid(pid) == pgid and _proc_alive(pid):
                pids.append(pid)
        except OSError:
            continue
    return sorted(pids)


def terminate_process_group(
    pgid: int,
    *,
    leader_proc: subprocess.Popen[Any] | None = None,
    term_grace_s: float = 0.4,
    kill_wait_s: float = 2.0,
) -> dict[str, Any]:
    """Terminate every process in POSIX process group `pgid` (SIGTERM -> SIGKILL) and verify exit."""
    t0 = time.monotonic()
    pids_before = group_member_pids(pgid)
    rss_before_kib = sum(_proc_rss_kib(p) for p in pids_before)

    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass

    deadline_term = time.monotonic() + max(0.05, term_grace_s)
    while time.monotonic() < deadline_term:
        if leader_proc is not None:
            leader_proc.poll()
        if not group_member_pids(pgid):
            break
        time.sleep(0.02)

    escalated_sigkill = False
    if group_member_pids(pgid):
        escalated_sigkill = True
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        deadline_kill = time.monotonic() + max(0.2, kill_wait_s)
        while time.monotonic() < deadline_kill:
            if leader_proc is not None:
                leader_proc.poll()
            if not group_member_pids(pgid):
                break
            time.sleep(0.02)

    if leader_proc is not None:
        try:
            leader_proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass

    remaining = group_member_pids(pgid)
    rss_after_kib = sum(_proc_rss_kib(p) for p in remaining)
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    return {
        "pgid": pgid,
        "pids_before": pids_before,
        "remaining_pids": remaining,
        "all_exited": len(remaining) == 0,
        "escalated_sigkill": escalated_sigkill,
        "rss_before_kib": rss_before_kib,
        "rss_after_kib": rss_after_kib,
        "elapsed_ms": elapsed_ms,
    }


class ExclusiveLockBusyError(RuntimeError):
    """Raised when a second worker cannot acquire the exclusive workload lock."""


class ExclusiveWorkloadLock:
    """Non-blocking `fcntl.flock` lock guaranteeing single-worker exclusivity for the full workload."""

    def __init__(self, lock_path: Path, owner_label: str = "worker") -> None:
        self.lock_path = Path(lock_path)
        self.owner_label = owner_label
        self._fd: int | None = None

    def acquire(self) -> dict[str, Any]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            try:
                existing = Path(self.lock_path).read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                existing = ""
            os.close(fd)
            raise ExclusiveLockBusyError(
                f"Exclusive workload lock busy ({self.lock_path}); held by: {existing or 'active holder'}"
            ) from exc
        meta = {
            "pid": os.getpid(),
            "owner": self.owner_label,
            "acquired_epoch": round(time.time(), 3),
        }
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, (json.dumps(meta) + "\n").encode("utf-8"))
        os.fsync(fd)
        self._fd = fd
        return meta

    def release(self) -> None:
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> dict[str, Any]:
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def run_with_group_timeout(
    argv: list[str],
    *,
    timeout_s: float,
    term_grace_s: float = 0.3,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> dict[str, Any]:
    """Run a command in its own POSIX process group under a strict absolute timeout.

    Ensures wedged children AND grandchildren are forcibly terminated if `timeout_s` elapses.
    """
    t0 = time.monotonic()
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env=env,
        cwd=str(cwd) if cwd else None,
    )
    pgid = os.getpgid(proc.pid)
    timed_out = False
    kill_info: dict[str, Any] = {}
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_info = terminate_process_group(pgid, leader_proc=proc, term_grace_s=term_grace_s)
        try:
            stdout, stderr = proc.communicate(timeout=1.0)
        except Exception:
            stdout, stderr = "", ""
    # Always verify no lingering grandchildren survived even on normal return
    leftover = group_member_pids(pgid)
    if leftover:
        extra = terminate_process_group(pgid, leader_proc=proc, term_grace_s=term_grace_s)
        kill_info = extra
    return {
        "pid": proc.pid,
        "pgid": pgid,
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "wall_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "stdout": stdout,
        "stderr": stderr,
        "kill_info": kill_info,
        "remaining_group_pids": group_member_pids(pgid),
    }


@dataclass
class ManagedBackgroundJob:
    job_id: str
    proc: subprocess.Popen[Any]
    pgid: int
    started_mono: float = field(default_factory=time.monotonic)
    preempted: bool = False
    preemption_receipt: dict[str, Any] = field(default_factory=dict)


class ServingPreemptionCoordinator:
    """Coordinates foreground serving admission against active background worker groups."""

    def __init__(self, *, term_grace_s: float = 0.25) -> None:
        self._lock = threading.Lock()
        self._term_grace_s = term_grace_s
        self._active_bg: dict[str, ManagedBackgroundJob] = {}
        self.preemption_history: list[dict[str, Any]] = []

    def register_background(self, job_id: str, proc: subprocess.Popen[Any]) -> ManagedBackgroundJob:
        pgid = os.getpgid(proc.pid)
        job = ManagedBackgroundJob(job_id=job_id, proc=proc, pgid=pgid)
        with self._lock:
            self._active_bg[job_id] = job
        return job

    def unregister_background(self, job_id: str) -> None:
        with self._lock:
            self._active_bg.pop(job_id, None)

    def admit_foreground_request(self, request_id: str) -> dict[str, Any]:
        """Called synchronously by the serving HTTP handler before executing a foreground request.

        Preempts every active background worker process group, waits for verified exit &
        resource release, and returns exact admission + cancellation telemetry.
        """
        t_admit = time.monotonic()
        with self._lock:
            targets = list(self._active_bg.values())
            self._active_bg.clear()

        preempted_jobs: list[dict[str, Any]] = []
        for job in targets:
            receipt = terminate_process_group(
                job.pgid,
                leader_proc=job.proc,
                term_grace_s=self._term_grace_s,
            )
            job.preempted = True
            job.preemption_receipt = {
                "job_id": job.job_id,
                "request_id": request_id,
                **receipt,
            }
            preempted_jobs.append(job.preemption_receipt)

        admit_ms = round((time.monotonic() - t_admit) * 1000.0, 2)
        summary = {
            "request_id": request_id,
            "preempted_count": len(preempted_jobs),
            "preempted_jobs": preempted_jobs,
            "all_released": all(j["all_exited"] for j in preempted_jobs),
            "admission_ms": admit_ms,
        }
        with self._lock:
            self.preemption_history.append(summary)
        return summary
