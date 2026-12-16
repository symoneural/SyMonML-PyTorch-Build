"""Optional NVIDIA NVTX range/marker instrumentation gated by `SYMON_NVTX=1`.

Off by default with zero runtime cost (no library loading, no ctypes FFI, no allocations).
When `SYMON_NVTX=1` is set in the environment, resolves NVTX via:
  1. `nvtx` Python package if installed, else
  2. `libnvtx3interop.so.1` (CUDA 13+ NVTX v3 header-interop library, CPU-only) or
     `libnvToolsExt.so.1` via `ctypes.CDLL`, else
  3. silent no-op (never imports torch or touches CUDA devices).
"""
from __future__ import annotations

import ctypes
import os
import threading
from typing import Any, Callable

_LOCK = threading.Lock()
_ENABLED: bool = os.environ.get("SYMON_NVTX", "").strip() == "1"
_BACKEND_INITIALIZED: bool = False
_PUSH_FN: Callable[[str], None] | None = None
_POP_FN: Callable[[], None] | None = None
_MARK_FN: Callable[[str], None] | None = None


class _NoopRange:
    __slots__ = ()

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


_NOOP_RANGE = _NoopRange()


class _ActiveRange:
    __slots__ = ("_name", "_pushed")

    def __init__(self, name: str) -> None:
        self._name = name
        self._pushed = False

    def __enter__(self) -> None:
        self._pushed = nvtx_push(self._name)
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if self._pushed:
            nvtx_pop()
            self._pushed = False
        return False


def _load_native_backend() -> tuple[Callable[[str], None], Callable[[], None], Callable[[str], None]] | None:
    try:
        import nvtx as _nvtx_pkg  # type: ignore[import-not-found]

        return (
            lambda name: _nvtx_pkg.push_range(message=name),
            lambda: _nvtx_pkg.pop_range(),
            lambda name: _nvtx_pkg.mark(message=name),
        )
    except Exception:
        pass

    candidates = (
        "libnvtx3interop.so.1",
        "/usr/local/cuda/lib64/libnvtx3interop.so.1",
        "libnvToolsExt.so.1",
        "libnvToolsExt.so",
    )
    for lib_name in candidates:
        try:
            lib = ctypes.CDLL(lib_name)
            push_a = lib.nvtxRangePushA
            push_a.argtypes = [ctypes.c_char_p]
            push_a.restype = ctypes.c_int
            pop_fn = lib.nvtxRangePop
            pop_fn.argtypes = []
            pop_fn.restype = ctypes.c_int
            mark_a = lib.nvtxMarkA
            mark_a.argtypes = [ctypes.c_char_p]
            mark_a.restype = None

            def _push(name: str, _fn: Any = push_a) -> None:
                _fn(name.encode("utf-8", errors="replace"))

            def _pop(_fn: Any = pop_fn) -> None:
                _fn()

            def _mark(name: str, _fn: Any = mark_a) -> None:
                _fn(name.encode("utf-8", errors="replace"))

            return (_push, _pop, _mark)
        except OSError:
            continue
        except AttributeError:
            continue
    return None


def _ensure_backend() -> None:
    global _BACKEND_INITIALIZED, _PUSH_FN, _POP_FN, _MARK_FN
    if _BACKEND_INITIALIZED:
        return
    with _LOCK:
        if _BACKEND_INITIALIZED:
            return
        loaded = _load_native_backend()
        if loaded is not None:
            _PUSH_FN, _POP_FN, _MARK_FN = loaded
        _BACKEND_INITIALIZED = True


def is_enabled() -> bool:
    """Return True iff `SYMON_NVTX=1` was active when initialized or refreshed."""
    return _ENABLED


def refresh_from_env() -> bool:
    """Re-read `SYMON_NVTX` from `os.environ` (primarily for isolated tests)."""
    global _ENABLED, _BACKEND_INITIALIZED, _PUSH_FN, _POP_FN, _MARK_FN
    with _LOCK:
        _ENABLED = os.environ.get("SYMON_NVTX", "").strip() == "1"
        if not _ENABLED:
            _BACKEND_INITIALIZED = False
            _PUSH_FN = None
            _POP_FN = None
            _MARK_FN = None
        return _ENABLED


def set_backend_for_tests(
    push_fn: Callable[[str], None] | None,
    pop_fn: Callable[[], None] | None,
    mark_fn: Callable[[str], None] | None,
    *,
    enabled: bool = True,
) -> None:
    """Install a deterministic in-memory recorder for unit tests."""
    global _ENABLED, _BACKEND_INITIALIZED, _PUSH_FN, _POP_FN, _MARK_FN
    with _LOCK:
        _ENABLED = bool(enabled)
        _PUSH_FN = push_fn
        _POP_FN = pop_fn
        _MARK_FN = mark_fn
        _BACKEND_INITIALIZED = True


def nvtx_push(name: str) -> bool:
    """Push an NVTX range when enabled. Returns True iff pushed (pair with `nvtx_pop`)."""
    if not _ENABLED:
        return False
    _ensure_backend()
    fn = _PUSH_FN
    if fn is None:
        return False
    fn(name)
    return True


def nvtx_pop() -> None:
    """Pop the current thread's NVTX range when enabled."""
    if not _ENABLED:
        return
    fn = _POP_FN
    if fn is not None:
        fn()


def nvtx_mark(name: str) -> None:
    """Emit an instantaneous NVTX marker when enabled."""
    if not _ENABLED:
        return
    _ensure_backend()
    fn = _MARK_FN
    if fn is not None:
        fn(name)


def nvtx_range(name: str) -> _NoopRange | _ActiveRange:
    """Return a zero-cost no-op context manager when off, or a balanced NVTX range when on."""
    if not _ENABLED:
        return _NOOP_RANGE
    return _ActiveRange(name)
