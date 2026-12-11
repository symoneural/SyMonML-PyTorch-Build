"""Ephemeral, best-effort-shreddable secret storage.

Secrets (API private keys, OAuth access/refresh tokens, PKCE verifiers) are held
in a mutable ``bytearray`` so their backing memory can be overwritten on logout
instead of lingering as an immutable ``str`` until the GC happens to reclaim it.

HONEST LIMITATION — read this:
    CPython gives *no guarantee* of true "shredding". Strings/bytes are immutable
    and may be copied by the interpreter, by logging, by tracebacks, or by the OS
    (swap, core dumps, hibernation). This module minimises exposure — mutable
    buffers, overwrite-on-clear, no value in ``__repr__``, never written to disk
    or logs by us — but a hardened deployment should also disable swap/core dumps
    and treat the host as trusted. We do not overstate this: "shred" here means
    "overwrite our buffer and drop every reference ASAP", not "guaranteed erase".
"""
from __future__ import annotations

import os
import threading
from typing import Optional


class SecretShredded(RuntimeError):
    """Raised when a secret is read after it has been shredded."""


def _overwrite(buf: bytearray) -> None:
    """Overwrite a bytearray in place: random pass, then zero pass."""
    n = len(buf)
    if n:
        buf[:] = os.urandom(n)
        for i in range(n):
            buf[i] = 0


class SecureBuffer:
    """Holds one secret in a mutable buffer that can be overwritten on demand.

    Usage:
        buf = SecureBuffer("super-secret-token")
        headers = {"Authorization": "Bearer " + buf.text()}  # copy, used briefly
        ...
        buf.shred()   # overwrite + release; idempotent

    Prefer short-lived copies from ``.bytes()`` / ``.text()`` and let them go out
    of scope quickly.
    """

    __slots__ = ("_buf", "_lock", "_shredded")

    def __init__(self, secret: "bytes | bytearray | str", *, encoding: str = "utf-8") -> None:
        caller_mutable = isinstance(secret, bytearray)
        if isinstance(secret, str):
            data = secret.encode(encoding)
        else:
            data = bytes(secret)
        self._buf: Optional[bytearray] = bytearray(data)
        # Best effort: if the caller handed us a mutable buffer, wipe theirs too.
        if caller_mutable:
            _overwrite(secret)  # type: ignore[arg-type]
        self._lock = threading.Lock()
        self._shredded = False

    @property
    def shredded(self) -> bool:
        return self._shredded

    def bytes(self) -> bytes:
        """Return a COPY of the secret bytes. Hold it as briefly as possible."""
        with self._lock:
            if self._buf is None:
                raise SecretShredded("secret has been shredded")
            return bytes(self._buf)

    def text(self, encoding: str = "utf-8") -> str:
        return self.bytes().decode(encoding)

    def shred(self) -> None:
        """Overwrite and release the secret. Safe to call more than once."""
        with self._lock:
            if self._buf is not None:
                _overwrite(self._buf)
                self._buf = None
            self._shredded = True

    def __enter__(self) -> "SecureBuffer":
        return self

    def __exit__(self, *_exc) -> None:
        self.shred()

    def __del__(self) -> None:  # pragma: no cover - GC timing dependent
        try:
            self.shred()
        except Exception:
            pass

    # Never leak the secret through debugging / logging hooks.
    def __repr__(self) -> str:
        return f"<SecureBuffer {'shredded' if self._shredded else 'live'} id=0x{id(self):x}>"

    __str__ = __repr__
