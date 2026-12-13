"""
engine/api/hooks/training_hook.py — Curated SymonTraining Controller Hook
=========================================================================
Controls SymonTraining strictly across OS process & filesystem boundaries
(ZERO cross-zone Python imports). Delegates catalog, read-only discovery, and
preflight validation into dedicated submodules while owning the thread-safe
single-GPU subprocess runner, wall-clock watchdog, and SSE log tailing.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from engine.api.hooks.training_catalog import (
    API_DATA_DIR,
    BASE_CKPT_REL,
    BASE_CKPT_SHA256,
    DATA_DIR_REL,
    FROZEN_SPLIT_DIGEST_REL,
    FROZEN_SPLIT_REL,
    GRAD_ACCUM,
    HELDOUT_FRESH_REL,
    LOGS_DIR,
    MANIFEST_DIGEST_REL,
    MANIFEST_REL,
    MAX_ASST_TOKEN_EPOCH_EXPOSURE,
    MAX_ITEM_EPOCH_EXPOSURE,
    MAX_STEPS_HARD_CAP,
    MICRO_BATCH,
    PIPELINE_2DAY_EXPORT_OUT_REL,
    PRETRAIN_CKPT_DIR_REL,
    RUNS_ROOT_REL,
    SAFE_STOP_MARGIN_SEC,
    SCRIPT_2DAY_REL,
    SOURCES_DIR_REL,
    STACK_ROOT,
    STEPS_PER_SEC_ESTIMATE,
    TARGET_RUN_HOURS,
    TARGET_RUN_SECONDS,
    TRAINING_ROOT,
    _build_job_catalog,
    _format_eta,
    _resolve_python,
    find_catalog_spec,
    parse_training_metrics,
    public_catalog,
    sha256_of_file,
)
from engine.api.hooks.training_discovery import (
    build_model_monitor,
    build_overview,
    build_simplified_overview,
    discover_datasets,
    discover_engines,
    discover_live_os_trainers,
    discover_models,
    discover_runs,
    find_latest_model_run_and_log,
    gpu_compute_mode_status,
    infer_model_id_from_cmd,
    model_display_name,
    read_watchdog_status,
    registry_models,
)
from engine.api.hooks.training_preflight import (
    read_first_token,
    run_preflight_pipeline_2day,
    run_preflight_sft_chat_7h,
)


class TrainingControlHook:
    """Thread-safe controller for launching, monitoring, and cleanly stopping SymonTraining jobs."""

    BASE_CKPT_REL = BASE_CKPT_REL
    BASE_CKPT_SHA256 = BASE_CKPT_SHA256
    DATA_DIR_REL = DATA_DIR_REL
    FROZEN_SPLIT_REL = FROZEN_SPLIT_REL
    FROZEN_SPLIT_DIGEST_REL = FROZEN_SPLIT_DIGEST_REL
    MANIFEST_REL = MANIFEST_REL
    MANIFEST_DIGEST_REL = MANIFEST_DIGEST_REL
    SOURCES_DIR_REL = SOURCES_DIR_REL
    HELDOUT_FRESH_REL = HELDOUT_FRESH_REL
    RUNS_ROOT_REL = RUNS_ROOT_REL
    TARGET_RUN_HOURS = TARGET_RUN_HOURS
    TARGET_RUN_SECONDS = TARGET_RUN_SECONDS
    SAFE_STOP_MARGIN_SEC = SAFE_STOP_MARGIN_SEC
    STEPS_PER_SEC_ESTIMATE = STEPS_PER_SEC_ESTIMATE
    MAX_STEPS_HARD_CAP = MAX_STEPS_HARD_CAP
    MICRO_BATCH = MICRO_BATCH
    GRAD_ACCUM = GRAD_ACCUM
    MAX_ITEM_EPOCH_EXPOSURE = MAX_ITEM_EPOCH_EXPOSURE
    MAX_ASST_TOKEN_EPOCH_EXPOSURE = MAX_ASST_TOKEN_EPOCH_EXPOSURE
    SCRIPT_2DAY_REL = SCRIPT_2DAY_REL
    PRETRAIN_CKPT_DIR_REL = PRETRAIN_CKPT_DIR_REL
    PIPELINE_2DAY_EXPORT_OUT_REL = PIPELINE_2DAY_EXPORT_OUT_REL

    class PreflightBlocked(RuntimeError):
        """Raised when start_job's launch-time preflight re-run returns `blocked`."""

        def __init__(self, verdict: dict[str, Any]) -> None:
            self.verdict = verdict
            reasons = "; ".join(verdict.get("reasons") or []) or "preflight blocked"
            super().__init__(reasons)

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        LOGS_DIR.mkdir(parents=True, exist_ok=True)

    def catalog(self) -> list[dict[str, Any]]:
        return public_catalog()

    def _find_spec(self, job_id: str) -> dict[str, Any]:
        return find_catalog_spec(job_id)

    def _active_gpu_job(self) -> dict[str, Any] | None:
        for job in self._jobs.values():
            if job["status"] == "running" and job["uses_gpu"]:
                return job
        return None

    def discover_datasets(self) -> list[dict[str, Any]]:
        return discover_datasets()

    def discover_runs(self) -> list[dict[str, Any]]:
        return discover_runs()

    def discover_engines(self) -> list[dict[str, Any]]:
        return discover_engines()

    def discover_models(self) -> list[dict[str, Any]]:
        return discover_models()

    def _registry_models(self) -> list[dict[str, Any]]:
        return registry_models()

    def _model_display_name(self, model_id: str) -> str:
        return model_display_name(model_id)

    @staticmethod
    def _infer_model_id_from_cmd(
        cmd: str,
        known_ids: list[str],
        wd: dict[str, Any] | None = None,
    ) -> str:
        return infer_model_id_from_cmd(cmd, known_ids, wd)

    def discover_live_os_trainers(self) -> list[dict[str, Any]]:
        return discover_live_os_trainers()

    def _find_latest_model_run_and_log(self, model_id: str) -> tuple[Path | None, dict[str, Any] | None]:
        return find_latest_model_run_and_log(self.list_jobs(limit=20), self._find_spec, model_id)

    def model_monitor(self, model_id: str, tail: int = 200) -> dict[str, Any]:
        return build_model_monitor(
            model_id,
            jobs=self.list_jobs(limit=20),
            find_spec=self._find_spec,
            tail=tail,
        )

    def gpu_compute_mode_status(self) -> dict[str, Any]:
        return gpu_compute_mode_status()

    def overview(self) -> dict[str, Any]:
        return build_overview(self.list_jobs(limit=20))

    def simplified_overview(self) -> dict[str, Any]:
        job_id = "sft_chat_7h_from_36k"
        with self._lock:
            running_job = next(
                (dict(j) for j in self._jobs.values() if j.get("job_id") == job_id and j.get("status") == "running"),
                None,
            )
            active_gpu = self._active_gpu_job() if running_job is None else None
        return build_simplified_overview(running_job=running_job, active_gpu_job=active_gpu)

    def _sha256_of_file(self, path: Path) -> str | None:
        return sha256_of_file(path)

    def preflight_sft_chat_7h(self) -> dict[str, Any]:
        return run_preflight_sft_chat_7h(self._active_gpu_job())

    def preflight_pipeline_2day(self) -> dict[str, Any]:
        return run_preflight_pipeline_2day(self._active_gpu_job())

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
        items.sort(key=lambda j: j["started_at"], reverse=True)
        out = []
        now = time.time()
        for j in items[:limit]:
            elapsed = (j["finished_at"] or now) - j["started_at"]
            out.append({**j, "elapsed_sec": round(max(0.0, elapsed), 1)})
        return out

    def get_job(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            if run_id not in self._jobs:
                raise KeyError(f"Unknown run_id: {run_id}")
            j = dict(self._jobs[run_id])
        now = time.time()
        j["elapsed_sec"] = round(max(0.0, (j["finished_at"] or now) - j["started_at"]), 1)
        return j

    def start_job(
        self,
        job_id: str,
        *,
        confirm_long_run: bool = False,
        on_before_gpu_start: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        spec = self._find_spec(job_id)
        if spec["long_run"] and not confirm_long_run:
            raise ValueError(
                f"Job '{job_id}' is a multi-hour run ({spec['est_time']}). Set confirm_long_run=true to start."
            )

        preflight_verdict: dict[str, Any] | None = None
        if job_id == "sft_chat_7h_from_36k":
            preflight_verdict = self.preflight_sft_chat_7h()
            if not preflight_verdict.get("ready"):
                raise self.PreflightBlocked(preflight_verdict)
        elif job_id == "pipeline_2day_pro":
            preflight_verdict = self.preflight_pipeline_2day()
            if not preflight_verdict.get("ready"):
                raise self.PreflightBlocked(preflight_verdict)

        with self._lock:
            if spec["uses_gpu"]:
                running = self._active_gpu_job()
                if running is not None:
                    raise RuntimeError(
                        f"GPU busy with running job '{running['job_id']}' (run_id={running['run_id']}). Stop it first."
                    )

            unloaded_model = False
            if spec["uses_gpu"] and on_before_gpu_start is not None:
                on_before_gpu_start()
                unloaded_model = True

            run_id = f"{job_id}_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}"
            log_path = LOGS_DIR / f"{run_id}.log"
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"

            run_cmd = list(spec["cmd"])
            resolved_out_dir: Path | None = None
            resolved_frozen_digest: str | None = None
            resolved_steps_cap: int | None = None
            if job_id == "sft_chat_7h_from_36k" and preflight_verdict is not None:
                resolved_frozen_digest = read_first_token(TRAINING_ROOT / self.FROZEN_SPLIT_DIGEST_REL)
                ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                resolved_out_dir = TRAINING_ROOT / self.RUNS_ROOT_REL / f"sft-chat-7h-{ts}"
                manifest_scope = (preflight_verdict.get("manifest") or {}).get("run_scope") or {}
                resolved_steps_cap = int(manifest_scope.get("max_steps_cap") or self.MAX_STEPS_HARD_CAP)
                replacements = {
                    "__FROZEN_SPLIT_DIGEST__": resolved_frozen_digest,
                    "__SFT_RUN_OUT_DIR__": str(resolved_out_dir),
                    "__MAX_STEPS_FROM_MANIFEST__": str(resolved_steps_cap),
                }
                run_cmd = [replacements.get(tok, tok) for tok in run_cmd]

            log_fh = log_path.open("w", encoding="utf-8")
            log_fh.write(f"=== SymonTraining Job: {spec['name']} ({run_id}) ===\n")
            log_fh.write(f"CMD : {' '.join(run_cmd)}\n")
            log_fh.write(f"CWD : {spec['cwd']}\n")
            log_fh.write(f"TIME: {datetime.now(timezone.utc).isoformat()}\n")
            if job_id == "sft_chat_7h_from_36k":
                log_fh.write(
                    f"RUN BUDGET: {self.TARGET_RUN_HOURS:.1f} hr wall-clock "
                    f"(SIGINT at T-{self.SAFE_STOP_MARGIN_SEC}s for atomic checkpoint)\n"
                )
            log_fh.write("=" * 72 + "\n\n")
            log_fh.flush()

            proc = subprocess.Popen(
                run_cmd,
                cwd=spec["cwd"],
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

            record: dict[str, Any] = {
                "run_id": run_id,
                "job_id": job_id,
                "name": spec["name"],
                "category": spec["category"],
                "uses_gpu": spec["uses_gpu"],
                "long_run": spec["long_run"],
                "unloaded_serving_model": unloaded_model,
                "pid": proc.pid,
                "status": "running",
                "returncode": None,
                "started_at": time.time(),
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "log_file": str(log_path),
                "resolved_cmd": run_cmd,
                "resolved_out_dir": str(resolved_out_dir) if resolved_out_dir else None,
                "resolved_frozen_split": (
                    str(TRAINING_ROOT / self.FROZEN_SPLIT_REL)
                    if job_id == "sft_chat_7h_from_36k" else None
                ),
                "resolved_frozen_split_digest": resolved_frozen_digest,
                "resolved_max_steps_cap": resolved_steps_cap,
                "max_runtime_sec": (
                    self.TARGET_RUN_SECONDS if job_id == "sft_chat_7h_from_36k" else None
                ),
                "safe_stop_margin_sec": (
                    self.SAFE_STOP_MARGIN_SEC if job_id == "sft_chat_7h_from_36k" else None
                ),
            }
            self._jobs[run_id] = record
            self._procs[run_id] = proc

            if job_id == "sft_chat_7h_from_36k":
                margin = self.SAFE_STOP_MARGIN_SEC
                budget = self.TARGET_RUN_SECONDS
                threading.Thread(
                    target=self._wall_clock_watchdog,
                    args=(run_id, budget - margin, budget, budget + 30),
                    daemon=True,
                    name=f"sft-7h-watchdog-{run_id}",
                ).start()

            threading.Thread(
                target=self._watch_proc,
                args=(run_id, proc, log_fh),
                daemon=True,
            ).start()
            return self.get_job(run_id)

    def _watch_proc(self, run_id: str, proc: subprocess.Popen, log_fh) -> None:
        rc = proc.wait()
        try:
            log_fh.write(f"\n=== Process exited with code {rc} ===\n")
            log_fh.flush()
            log_fh.close()
        except Exception:
            pass
        with self._lock:
            job = self._jobs.get(run_id)
            if job is not None:
                if job["status"] == "stopping":
                    job["status"] = "stopped"
                else:
                    job["status"] = "succeeded" if rc == 0 else "failed"
                job["returncode"] = rc
                job["finished_at"] = time.time()
            self._procs.pop(run_id, None)

    def _wall_clock_watchdog(
        self,
        run_id: str,
        sigint_at_sec: float,
        sigterm_at_sec: float,
        sigkill_at_sec: float,
    ) -> None:
        """Enforce the 7-hour wall-clock budget with a graceful stop ladder."""

        def _gate_proc(strict: bool) -> tuple[subprocess.Popen | None, float]:
            with self._lock:
                job = self._jobs.get(run_id)
                proc = self._procs.get(run_id)
                if job is None or proc is None:
                    return None, 0.0
                if strict and job["status"] != "running":
                    return None, 0.0
                if proc.poll() is not None:
                    return None, 0.0
                return proc, max(0.0, time.time() - job["started_at"])

        for at_sec, sig_num, label, strict in (
            (sigint_at_sec, signal.SIGINT, "sigint", True),
            (sigterm_at_sec, signal.SIGTERM, "sigterm", False),
            (sigkill_at_sec, signal.SIGKILL, "sigkill", False),
        ):
            proc, elapsed = _gate_proc(strict)
            if proc is None:
                return
            remaining = at_sec - elapsed
            if remaining > 0:
                time.sleep(remaining)
            proc, _ = _gate_proc(strict)
            if proc is None:
                return
            try:
                os.killpg(os.getpgid(proc.pid), sig_num)
            except (ProcessLookupError, PermissionError):
                return
            with self._lock:
                job = self._jobs.get(run_id)
                if job is not None:
                    if job["status"] == "running":
                        job["status"] = "stopping"
                    job.setdefault("stop_signals_sent", []).append(label)

    def stop_job(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            if run_id not in self._jobs:
                raise KeyError(f"Unknown run_id: {run_id}")
            proc = self._procs.get(run_id)
            job = self._jobs[run_id]
            if proc is None or proc.poll() is not None:
                return self.get_job(run_id)
            job["status"] = "stopping"

        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGINT)
        except ProcessLookupError:
            pass

        def _escalate() -> None:
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass

        threading.Thread(target=_escalate, daemon=True).start()
        return self.get_job(run_id)

    def read_logs(self, run_id: str, tail: int = 200) -> dict[str, Any]:
        job = self.get_job(run_id)
        log_path = Path(job["log_file"])
        if not log_path.is_file():
            return {"run_id": run_id, "status": job["status"], "lines": [], "text": ""}
        raw = log_path.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        sliced = lines[-max(1, min(tail, 2000)) :]
        return {
            "run_id": run_id,
            "status": job["status"],
            "returncode": job["returncode"],
            "elapsed_sec": job["elapsed_sec"],
            "total_lines": len(lines),
            "metrics": parse_training_metrics(raw),
            "text": "\n".join(sliced),
        }

    @staticmethod
    def _read_watchdog_status() -> dict[str, Any] | None:
        return read_watchdog_status()

    def active_or_latest_metrics(self) -> dict[str, Any] | None:
        wd = read_watchdog_status()
        jobs = self.list_jobs(limit=5)
        if jobs:
            target = next((j for j in jobs if j["status"] in ("running", "stopping")), jobs[0])
            log_path = Path(target["log_file"])
            raw = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
            return {
                "job": target,
                "metrics": parse_training_metrics(raw),
                "log_tail": "\n".join(raw.splitlines()[-120:]),
                "watchdog": wd,
            }
        os_trainers = self.discover_live_os_trainers()
        if os_trainers:
            mid = os_trainers[0].get("model_id") or "symon-27b"
            model_name = self._model_display_name(mid)
            lp, rinfo = self._find_latest_model_run_and_log(mid)
            active_st = None
            if wd and wd.get("status") in ("running", "paused_thermal"):
                active_st = next((s for s in (wd.get("stages") or []) if s.get("status") == "running"), None)
                if active_st and active_st.get("log_file") and Path(active_st["log_file"]).is_file():
                    wd_mid = self._infer_model_id_from_cmd("", [str(m.get("id")) for m in self._registry_models()], wd)
                    if wd_mid == mid:
                        lp = Path(active_st["log_file"])
            raw = lp.read_text(encoding="utf-8", errors="replace") if lp and lp.is_file() else ""
            run_label = f"{model_name} · {active_st['name']}" if active_st and active_st.get("name") else f"Terminal Run ({model_name})"
            return {
                "active_training_model_id": mid,
                "job": {
                    "run_id": f"os_pid_{os_trainers[0]['pid']}",
                    "job_id": mid,
                    "model_id": mid,
                    "model_name": model_name,
                    "name": run_label,
                    "status": "running",
                    "log_file": str(lp) if lp else None,
                    "elapsed_sec": os_trainers[0].get("elapsed_sec", 0),
                },
                "metrics": parse_training_metrics(raw),
                "log_tail": "\n".join(raw.splitlines()[-120:]),
                "watchdog": wd,
                "run_info": rinfo,
            }
        lp, rinfo = self._find_latest_model_run_and_log("symon-27b")
        if lp and lp.is_file():
            raw = lp.read_text(encoding="utf-8", errors="replace")
            return {
                "job": {
                    "run_id": lp.parent.name,
                    "job_id": "symon-27b",
                    "name": f"Latest Disk Log ({lp.parent.name})",
                    "status": "completed",
                    "log_file": str(lp),
                },
                "metrics": parse_training_metrics(raw),
                "log_tail": "\n".join(raw.splitlines()[-120:]),
                "watchdog": wd,
                "run_info": rinfo,
            }
        return None

    def stream_logs(self, run_id: str) -> Iterator[str]:
        """Yield SSE log + parsed metrics frames until the process finishes and reaches EOF."""
        job = self.get_job(run_id)
        log_path = Path(job["log_file"])
        pos = 0
        while True:
            if log_path.is_file():
                with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos = fh.tell()
                if chunk:
                    yield f"data: {json.dumps({'type': 'log', 'text': chunk})}\n\n"
                    full_raw = log_path.read_text(encoding="utf-8", errors="replace")
                    yield f"data: {json.dumps({'type': 'metrics', 'metrics': parse_training_metrics(full_raw)})}\n\n"
            cur = self.get_job(run_id)
            if cur["status"] not in ("running", "stopping"):
                if log_path.is_file():
                    with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                        fh.seek(pos)
                        tail_chunk = fh.read()
                    if tail_chunk:
                        yield f"data: {json.dumps({'type': 'log', 'text': tail_chunk})}\n\n"
                    full_raw = log_path.read_text(encoding="utf-8", errors="replace")
                    yield f"data: {json.dumps({'type': 'metrics', 'metrics': parse_training_metrics(full_raw)})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'job': cur})}\n\n"
                break
            time.sleep(0.5)
