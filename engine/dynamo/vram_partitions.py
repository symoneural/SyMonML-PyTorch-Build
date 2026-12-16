"""RTX 5070 Ti 4-Partition VRAM Ledger & NVIDIA GPU Memory Service (GMS) Controller.

Aligns Symon's co-resident 4-partition VRAM specification (15.92 GiB / 16,303 MiB total):
  - Encoder:           1.50 GiB (1,536 MiB)
  - LLM Decoder:       7.50 GiB (7,680 MiB)
  - Diffusers Decoder: 3.50 GiB (3,584 MiB)
  - Auxiliary Driver:  3.42 GiB (3,503 MiB) — KV cache, shared handoff, CUDA runtime & desktop headroom

Each partition maps onto an isolated NVIDIA GPU Memory Service (`gpu_memory_service`) AF_UNIX
socket backed by CUDA VMM (`cuMemCreate` / `cuMemExportToShareableHandle` / `SCM_RIGHTS`),
supporting zero-copy writer->reader sharing and VA-stable unmap/remap under VRAM pressure.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MIB = 1024 * 1024
GIB = 1024 * MIB
RTX_5070TI_TOTAL_MIB = 16_303
DEFAULT_GMS_GRANULARITY_BYTES = 2 * MIB  # Verified on RTX 5070 Ti (sm_120, driver 615.71.10)


def align_up_vmm(size_bytes: int, granularity_bytes: int = DEFAULT_GMS_GRANULARITY_BYTES) -> int:
    """Round `size_bytes` upward to the CUDA VMM allocation granularity (2 MiB on Blackwell)."""
    if size_bytes < 0:
        raise ValueError(f"size_bytes must be non-negative, got {size_bytes}")
    if granularity_bytes <= 0:
        raise ValueError(f"granularity_bytes must be positive, got {granularity_bytes}")
    if size_bytes == 0:
        return 0
    return ((size_bytes + granularity_bytes - 1) // granularity_bytes) * granularity_bytes


@dataclass(frozen=True)
class VramPartition:
    """One named VRAM partition inside the RTX 5070 Ti 15.92 GiB ceiling."""

    name: str
    role: str
    budget_mib: int
    weight_format: str
    gms_tag: str
    socket_filename: str

    @property
    def budget_bytes(self) -> int:
        return self.budget_mib * MIB

    @property
    def budget_gib(self) -> float:
        return round(self.budget_mib / 1024.0, 2)

    @property
    def vmm_aligned_bytes(self) -> int:
        return (self.budget_bytes // DEFAULT_GMS_GRANULARITY_BYTES) * DEFAULT_GMS_GRANULARITY_BYTES

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "role": self.role,
            "budget_mib": self.budget_mib,
            "budget_gib": self.budget_gib,
            "budget_bytes": self.budget_bytes,
            "vmm_aligned_bytes": self.vmm_aligned_bytes,
            "weight_format": self.weight_format,
            "gms_tag": self.gms_tag,
            "socket_filename": self.socket_filename,
        }


SYMON_5070TI_PARTITIONS: tuple[VramPartition, ...] = (
    VramPartition(
        name="encoder",
        role="Standalone Vision/Text Encoder -> Shared Handoff Buffer",
        budget_mib=1536,  # 1.50 GiB
        weight_format="MXFP8 E4M3 (1x32 UE8M0)",
        gms_tag="symon.encoder",
        socket_filename="gms_encoder.sock",
    ),
    VramPartition(
        name="llm_decoder",
        role="Primary LLM Decoder (Dynamo Worker)",
        budget_mib=7680,  # 7.50 GiB
        weight_format="MXFP8 E4M3 / 1-byte Pair-LUT",
        gms_tag="symon.llm_decoder",
        socket_filename="gms_llm_decoder.sock",
    ),
    VramPartition(
        name="diffusers_decoder",
        role="Diffusers Decoder (FP8 UNet/DiT + BF16 VAE)",
        budget_mib=3584,  # 3.50 GiB
        weight_format="MXFP8 E4M3 (VAE BF16)",
        gms_tag="symon.diffusers_decoder",
        socket_filename="gms_diffusers_decoder.sock",
    ),
    VramPartition(
        name="auxiliary_driver",
        role="KV Cache, Shared Handoff Projectors, CUDA Runtime & Desktop Headroom",
        budget_mib=3503,  # 3.42 GiB
        weight_format="BF16 / FP8 KV + Shared Handoff",
        gms_tag="symon.auxiliary",
        socket_filename="gms_auxiliary.sock",
    ),
)


@dataclass(frozen=True)
class VramPartitionPlan:
    """Validated multi-partition GPU VRAM budget."""

    device_name: str
    device_index: int
    ceiling_mib: int
    vmm_granularity_bytes: int
    partitions: tuple[VramPartition, ...]

    def __post_init__(self) -> None:
        total = sum(p.budget_mib for p in self.partitions)
        if total > self.ceiling_mib:
            raise ValueError(
                f"Partition sum {total} MiB exceeds GPU ceiling {self.ceiling_mib} MiB"
            )
        names = [p.name for p in self.partitions]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate partition names in plan: {names}")

    @property
    def allocated_mib(self) -> int:
        return sum(p.budget_mib for p in self.partitions)

    @property
    def unallocated_mib(self) -> int:
        return self.ceiling_mib - self.allocated_mib

    def get(self, name: str) -> VramPartition:
        for p in self.partitions:
            if p.name == name:
                return p
        raise KeyError(f"Unknown VRAM partition: {name!r}")

    def socket_path(self, runtime_dir: Path, name: str) -> Path:
        part = self.get(name)
        return Path(runtime_dir) / part.socket_filename

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_name": self.device_name,
            "device_index": self.device_index,
            "ceiling_mib": self.ceiling_mib,
            "ceiling_gib": round(self.ceiling_mib / 1024.0, 2),
            "allocated_mib": self.allocated_mib,
            "unallocated_mib": self.unallocated_mib,
            "vmm_granularity_bytes": self.vmm_granularity_bytes,
            "partitions": [p.to_dict() for p in self.partitions],
        }


def build_symon_5070ti_plan(device_index: int = 0) -> VramPartitionPlan:
    """Return the locked 15.92 GiB (16,303 MiB) RTX 5070 Ti 4-partition VRAM plan."""
    return VramPartitionPlan(
        device_name="NVIDIA GeForce RTX 5070 Ti",
        device_index=device_index,
        ceiling_mib=RTX_5070TI_TOTAL_MIB,
        vmm_granularity_bytes=DEFAULT_GMS_GRANULARITY_BYTES,
        partitions=SYMON_5070TI_PARTITIONS,
    )


class GmsPartitionController:
    """Manages one NVIDIA GPU Memory Service (`gpu_memory_service`) server for a VRAM partition.

    Runs the GMS AF_UNIX server cleanly in a background thread so writers can allocate CUDA VMM
    backing pages, publish metadata/layout, and commit them for zero-copy RO sharing across
    multiple worker processes (or unmap/remap under VRAM pressure).
    """

    def __init__(
        self,
        *,
        socket_path: str | Path,
        partition: VramPartition,
        device_index: int = 0,
        allocation_retry_timeout: float = 5.0,
    ) -> None:
        self.socket_path = Path(socket_path)
        self.partition = partition
        self.device_index = int(device_index)
        self.allocation_retry_timeout = float(allocation_retry_timeout)
        self._server: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task[None] | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._err: BaseException | None = None

    @staticmethod
    def gms_available() -> bool:
        try:
            import gpu_memory_service  # noqa: F401
            return True
        except ImportError:
            return False

    def start(self, timeout: float = 5.0) -> None:
        """Start the NVIDIA GMS AF_UNIX server for this partition."""
        from gpu_memory_service.server.rpc import GMSRPCServer

        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            self.socket_path.unlink()
        self._server = GMSRPCServer(
            str(self.socket_path),
            device=self.device_index,
            allocation_retry_interval=0.1,
            allocation_retry_timeout=self.allocation_retry_timeout,
        )
        self._ready.clear()
        self._err = None

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)

            async def _serve() -> None:
                serve_task = asyncio.create_task(self._server.serve())
                deadline = time.monotonic() + timeout
                while not self.socket_path.exists():
                    if serve_task.done():
                        await serve_task
                        return
                    if time.monotonic() > deadline:
                        serve_task.cancel()
                        raise TimeoutError(f"GMS socket {self.socket_path} did not appear")
                    await asyncio.sleep(0.01)
                self._ready.set()
                try:
                    await serve_task
                finally:
                    if getattr(self._server, "_server", None) is not None:
                        self._server._server.close()
                        try:
                            await self._server._server.wait_closed()
                        except Exception:
                            pass
                    allocs = getattr(getattr(self._server, "_gms", None), "_allocations", None)
                    if allocs is not None and hasattr(allocs, "clear_all"):
                        allocs.clear_all()
                    elif allocs is not None and hasattr(allocs, "clear"):
                        allocs.clear()

            try:
                self._task = loop.create_task(_serve())
                loop.run_until_complete(self._task)
            except asyncio.CancelledError:
                pass
            except BaseException as exc:  # noqa: BLE001
                self._err = exc
                self._ready.set()
            finally:
                loop.close()

        self._thread = threading.Thread(
            target=_runner,
            name=f"symon-gms-{self.partition.name}",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=timeout):
            raise TimeoutError(f"GMS server for {self.partition.name} did not start within {timeout}s")
        if self._err is not None:
            raise RuntimeError(f"GMS server failed to start: {self._err}") from self._err

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the GMS server cleanly and unlink its Unix socket."""
        loop = self._loop
        task = self._task
        if loop is not None and task is not None and not loop.is_closed():
            loop.call_soon_threadsafe(task.cancel)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass

    def runtime_state(self) -> dict[str, Any]:
        """Return live GMS server state snapshot."""
        if self._server is None:
            return {"running": False, "partition": self.partition.name}
        st = self._server._gms.get_runtime_state()
        return {
            "running": True,
            "partition": self.partition.name,
            "socket_path": str(self.socket_path),
            "state": st.state,
            "committed": bool(st.committed),
            "is_ready": bool(st.is_ready),
            "allocation_count": int(st.allocation_count),
            "ro_session_count": int(st.ro_session_count),
            "has_rw_session": bool(st.has_rw_session),
            "memory_layout_hash": str(st.memory_layout_hash or ""),
        }

    def __enter__(self) -> "GmsPartitionController":
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def run_gms_cuda_vmm_roundtrip(
    *,
    runtime_dir: Path,
    alloc_mib: int = 4,
    device_index: int = 0,
    max_existing_used_mib: int = 12_000,
) -> dict[str, Any]:
    """Execute a bounded real-hardware NVIDIA GMS CUDA VMM writer -> commit -> reader -> unmap/remap proof.

    Safety guard: checks NVML free VRAM first and refuses to run if live GPU usage exceeds
    `max_existing_used_mib` (protecting live production Symon 27B if loaded).
    """
    import ctypes

    from gpu_memory_service.client.memory_manager import GMSClientMemoryManager
    from gpu_memory_service.common.locks import RequestedLockType
    from gpu_memory_service.common.vmm import get_vmm

    plan = build_symon_5070ti_plan(device_index=device_index)
    part = plan.get("auxiliary_driver")
    alloc_bytes = align_up_vmm(alloc_mib * MIB, plan.vmm_granularity_bytes)
    if alloc_bytes > 64 * MIB:
        raise ValueError(f"Smoke test allocation capped at 64 MiB for safety (requested {alloc_mib} MiB)")

    vmm = get_vmm()
    vmm.ensure_initialized()
    free_before, total_bytes = vmm.device_memory_info(device_index)
    used_before_mib = (total_bytes - free_before) / MIB
    if used_before_mib > max_existing_used_mib:
        raise RuntimeError(
            f"Refusing GMS hardware smoke test: GPU already using {used_before_mib:.1f} MiB "
            f"(limit {max_existing_used_mib} MiB; live model likely loaded)."
        )

    sock = Path(runtime_dir) / f"gms_smoke_{os.getpid()}.sock"
    t0 = time.perf_counter()
    payload = (b"SYMON-DYNAMO-GMS-BLACKWELL-SM120!" * 128)[:4096]
    expected_sha = hashlib.sha256(payload).hexdigest()

    with GmsPartitionController(socket_path=sock, partition=part, device_index=device_index) as ctrl:
        # 1. Writer allocates CUDA VMM backing memory, maps RW, writes pattern, commits layout
        writer = GMSClientMemoryManager(str(sock), device=device_index)
        writer.connect(RequestedLockType.RW)
        try:
            writer_va = writer.create_mapping(size=alloc_bytes, tag="symon.handoff.smoke")
            mapping = writer.mappings[writer_va]
            stream = vmm.stream_create_nonblocking()
            try:
                src_buf = ctypes.create_string_buffer(payload, len(payload))
                vmm.memcpy_h2d_async(writer_va, ctypes.addressof(src_buf), len(payload), stream)
                vmm.stream_synchronize(stream)
            finally:
                vmm.stream_destroy(stream)
            writer.metadata_put("symon/handoff/v1", mapping.allocation_id, 0, expected_sha.encode("ascii"))
            writer.commit()
            alloc_id = mapping.allocation_id
        finally:
            writer.close()

        # 2. Independent Reader connects RO, imports the SAME physical CUDA VMM FD via SCM_RIGHTS,
        # verifies byte-exact SHA-256, then tests VA-stable unmap_all_vas() -> remap_all_vas()!
        reader = GMSClientMemoryManager(str(sock), device=device_index)
        reader.connect(RequestedLockType.RO)
        try:
            layout_hash = reader.get_memory_layout_hash()
            meta = reader.metadata_get("symon/handoff/v1")
            if meta is None:
                raise RuntimeError("Reader did not observe published metadata key 'symon/handoff/v1'")
            meta_alloc_id, meta_offset, meta_bytes = meta
            va_before_unmap = reader.create_mapping(allocation_id=meta_alloc_id)
            stream = vmm.stream_create_nonblocking()
            try:
                dst_buf = ctypes.create_string_buffer(len(payload))
                vmm.memcpy_d2h_async(
                    ctypes.addressof(dst_buf),
                    va_before_unmap + meta_offset,
                    len(payload),
                    stream,
                )
                vmm.stream_synchronize(stream)
                read_sha_initial = hashlib.sha256(dst_buf.raw).hexdigest()

                # Exercise VA-stable unmap -> remap under simulated VRAM pressure
                reader.unmap_all_vas()
                reader.remap_all_vas()
                va_after_remap = reader.create_mapping(allocation_id=meta_alloc_id)
                dst_buf2 = ctypes.create_string_buffer(len(payload))
                vmm.memcpy_d2h_async(
                    ctypes.addressof(dst_buf2),
                    va_after_remap + meta_offset,
                    len(payload),
                    stream,
                )
                vmm.stream_synchronize(stream)
                read_sha_after_remap = hashlib.sha256(dst_buf2.raw).hexdigest()
            finally:
                vmm.stream_destroy(stream)
            state_while_active = ctrl.runtime_state()
        finally:
            reader.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    free_after, _ = vmm.device_memory_info(device_index)
    return {
        "ok": (
            read_sha_initial == expected_sha
            and read_sha_after_remap == expected_sha
            and meta_bytes.decode("ascii") == expected_sha
            and va_before_unmap == va_after_remap
        ),
        "device_index": device_index,
        "granularity_bytes": plan.vmm_granularity_bytes,
        "allocated_bytes": alloc_bytes,
        "allocation_id": alloc_id,
        "layout_hash": layout_hash,
        "writer_va_hex": hex(writer_va),
        "reader_va_hex": hex(va_before_unmap),
        "va_preserved_across_unmap_remap": va_before_unmap == va_after_remap,
        "sha256_verified": read_sha_initial == expected_sha == read_sha_after_remap,
        "elapsed_ms": elapsed_ms,
        "vram_free_before_mib": round(free_before / MIB, 1),
        "vram_free_after_mib": round(free_after / MIB, 1),
        "server_state_while_active": state_while_active,
    }
