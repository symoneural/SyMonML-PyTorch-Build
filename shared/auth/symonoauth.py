"""SymonOAuth Custom Ephemeral Auth Runtime — Authenticate & Shred.

Design goals:
  - Zero credentials written to disk (no .env files, no static tokens in MCP
    configs, no temp files, no shell history or argv exposure).
  - Linux process hardening: disables core dumps (`RLIMIT_CORE=0`) and marks
    the process non-dumpable (`prctl(PR_SET_DUMPABLE, 0)`).
  - Mutable `SecretBuffer` (`bytearray`) overwritten in-place with zeros via
    `ctypes.memset` on shred, TTL expiry, or process shutdown.
  - Password/input credentials are shredded immediately after authenticating
    against SymonStack (`/api/auth/login`), leaving only a short-lived,
    revocable session token in RAM that is actively revoked (`/api/auth/logout`)
    and zeroed when shredded or expired.
  - Ephemeral handoff to child runtimes uses either a one-shot anonymous
    `os.pipe()` file descriptor (`SYMONOAUTH_FD`, immediately closed & scrubbed
    from `os.environ`) or a RAM-only `AF_UNIX` socket in `$XDG_RUNTIME_DIR`
    (`tmpfs`, mode `0600`, Linux `SO_PEERCRED` peer-UID verified).

Honest CPython boundary:
  Temporary Python `str` values created when passing a credential into third-party
  SDKs (`swarms`, `psycopg`, `urllib`) live on the Python heap until garbage
  collection; `PR_SET_DUMPABLE=0`, `RLIMIT_CORE=0`, short `str` scopes,
  `ctypes.memset` on owned buffers, `gc.collect()`, and active session revocation
  minimize exposure and prevent persistence to disk.
"""

from __future__ import annotations

import atexit
import ctypes
import gc
import json
import logging
import os
import resource
import socket
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.cookies import SimpleCookie
from pathlib import Path
from types import TracebackType
from typing import Any, Self

logger = logging.getLogger("symon.oauth.runtime")

SYMONOAUTH_FD_ENV = "SYMONOAUTH_FD"
SYMONOAUTH_SOCKET_ENV = "SYMONOAUTH_SOCKET"
DEFAULT_BROKER_TTL_SEC = 1800  # 30 minutes
MIN_BROKER_TTL_SEC = 30
MAX_BROKER_TTL_SEC = 28_800  # 8 hours

_PR_SET_DUMPABLE = 4
_SO_PEERCRED = getattr(socket, "SO_PEERCRED", 17)
_MAX_FD_PAYLOAD_BYTES = 256 * 1024
_MAX_SOCKET_LINE_BYTES = 64 * 1024


class SymonOAuthError(RuntimeError):
    """Base error raised by the SymonOAuth ephemeral runtime."""


class SymonOAuthAuthError(SymonOAuthError):
    """Raised when live credential authentication fails."""


def _zero_bytearray(buf: bytearray) -> None:
    """Overwrite a mutable bytearray in place with zero bytes using ctypes.memset."""
    size = len(buf)
    if size > 0:
        raw = (ctypes.c_char * size).from_buffer(buf)
        ctypes.memset(raw, 0, size)
        del raw
    buf.clear()


def harden_process_memory() -> dict[str, bool]:
    """Disable core dumps and mark the current Linux process non-dumpable."""
    core_disabled = False
    non_dumpable = False

    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        core_disabled = True
    except (OSError, ValueError):
        core_disabled = False

    if sys.platform.startswith("linux"):
        try:
            libc = ctypes.CDLL("libc.so.6", use_errno=True)
            rc = libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)
            non_dumpable = rc == 0
        except OSError:
            non_dumpable = False

    return {"core_disabled": core_disabled, "non_dumpable": non_dumpable}


class SecretBuffer:
    """In-memory mutable secret wrapper that zeroizes bytes on shred/exit."""

    def __init__(self, initial: str | bytes | bytearray) -> None:
        if isinstance(initial, str):
            raw = initial.encode("utf-8")
            self._buf = bytearray(raw)
        elif isinstance(initial, (bytes, bytearray)):
            self._buf = bytearray(initial)
        else:
            raise TypeError("SecretBuffer requires str, bytes, or bytearray.")
        self._lock = threading.Lock()
        self._shredded = False

    @property
    def is_shredded(self) -> bool:
        with self._lock:
            return self._shredded

    def reveal_bytes(self) -> bytes:
        with self._lock:
            if self._shredded:
                raise SymonOAuthError("SecretBuffer has already been shredded.")
            return bytes(self._buf)

    def reveal_str(self) -> str:
        return self.reveal_bytes().decode("utf-8")

    def shred(self) -> None:
        with self._lock:
            if self._shredded:
                return
            _zero_bytearray(self._buf)
            self._shredded = True
        gc.collect()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.shred()

    def __del__(self) -> None:
        try:
            self.shred()
        except Exception:  # noqa: BLE001, S110 — finalizer must never raise
            pass

    def __repr__(self) -> str:
        state = "SHREDDED" if self._shredded else "REDACTED"
        return f"<SecretBuffer [{state}]>"


class SymonOAuthVault:
    """TTL-bounded in-memory secret vault with automatic & explicit shredding."""

    def __init__(self, *, ttl_sec: int | None = None) -> None:
        self._lock = threading.Lock()
        self._slots: dict[str, SecretBuffer] = {}
        self._revoke_callbacks: list[Callable[[], None]] = []
        self._shredded = False
        self._expires_at: float | None = (
            time.monotonic() + max(1, int(ttl_sec)) if ttl_sec is not None else None
        )
        self._fd_ingested = False

    def ttl_remaining_sec(self) -> float | None:
        with self._lock:
            if self._expires_at is None:
                return None
            return max(0.0, self._expires_at - time.monotonic())

    def is_expired(self) -> bool:
        with self._lock:
            return self._expires_at is not None and time.monotonic() >= self._expires_at

    def set_secret(self, name: str, value: str | bytes | bytearray | SecretBuffer) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Secret name must not be empty.")
        buf = value if isinstance(value, SecretBuffer) else SecretBuffer(value)
        with self._lock:
            if self._shredded:
                buf.shred()
                raise SymonOAuthError("Vault has been shredded.")
            old = self._slots.get(clean_name)
            if old is not None and old is not buf:
                old.shred()
            self._slots[clean_name] = buf

    def add_revoke_callback(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if not self._shredded:
                self._revoke_callbacks.append(callback)

    def keys(self) -> list[str]:
        if self.is_expired():
            self.shred_all()
            return []
        with self._lock:
            return sorted(self._slots.keys())

    def get(self, name: str) -> str | None:
        if self.is_expired():
            self.shred_all()
            return None
        with self._lock:
            if self._shredded:
                return None
            buf = self._slots.get(name.strip())
            if buf is None or buf.is_shredded:
                return None
            return buf.reveal_str()

    def pop_secret(self, name: str) -> SecretBuffer | None:
        with self._lock:
            return self._slots.pop(name.strip(), None)

    def ingest_from_fd(self, fd: int) -> list[str]:
        """Read JSON secret map once from an anonymous pipe FD, then close & zero buffer."""
        raw_buf = bytearray()
        try:
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                raw_buf.extend(chunk)
                if len(raw_buf) > _MAX_FD_PAYLOAD_BYTES:
                    raise SymonOAuthError("SymonOAuth FD payload exceeded safety limit.")
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

        loaded_keys: list[str] = []
        try:
            if not raw_buf:
                return []
            decoded = json.loads(raw_buf.decode("utf-8"))
            if not isinstance(decoded, dict):
                raise SymonOAuthError("SymonOAuth FD payload must be a JSON object.")
            for key, val in decoded.items():
                if isinstance(key, str) and isinstance(val, str) and key.strip() and val.strip():
                    self.set_secret(key.strip(), val)
                    loaded_keys.append(key.strip())
        finally:
            _zero_bytearray(raw_buf)
            gc.collect()
        return sorted(loaded_keys)

    def ingest_from_env_fd(self) -> list[str]:
        """Consume `SYMONOAUTH_FD` once if set and immediately remove it from `os.environ`."""
        with self._lock:
            if self._fd_ingested:
                return []
            raw_fd = os.environ.pop(SYMONOAUTH_FD_ENV, "").strip()
            self._fd_ingested = True
        if not raw_fd:
            return []
        try:
            fd_num = int(raw_fd)
        except ValueError as exc:
            raise SymonOAuthError("Invalid SYMONOAUTH_FD descriptor.") from exc
        if fd_num < 3:
            raise SymonOAuthError("SYMONOAUTH_FD must be a non-stdio file descriptor (>= 3).")
        harden_process_memory()
        return self.ingest_from_fd(fd_num)

    def shred_all(self) -> None:
        """Revoke live sessions and zeroize every secret buffer in memory."""
        with self._lock:
            callbacks = list(self._revoke_callbacks)
            self._revoke_callbacks.clear()
            slots = list(self._slots.values())
            self._slots.clear()
            self._shredded = True

        # Run revoke callbacks BEFORE wiping buffers if any callback uses a separate copy,
        # or run safely with exceptions suppressed so every buffer is guaranteed zeroed.
        for cb in callbacks:
            try:
                cb()
            except Exception:  # noqa: BLE001 — revocation errors must never block zeroization
                logger.warning("SymonOAuth session revocation callback failed during shred")

        for buf in slots:
            buf.shred()
        gc.collect()


def write_payload_pipe(secrets: dict[str, str]) -> int:
    """Create an anonymous inheritable pipe carrying secrets in RAM only; return read FD."""
    read_fd, write_fd = os.pipe()
    os.set_inheritable(read_fd, True)
    os.set_inheritable(write_fd, False)
    payload_buf = bytearray(json.dumps(secrets, ensure_ascii=False).encode("utf-8"))
    view: memoryview | None = None
    try:
        view = memoryview(payload_buf)
        sent = 0
        while sent < len(payload_buf):
            written = os.write(write_fd, view[sent:])
            if written <= 0:
                raise SymonOAuthError("Failed writing secrets into anonymous pipe.")
            sent += written
    except Exception:
        try:
            os.close(read_fd)
        except OSError:
            pass
        raise
    finally:
        if view is not None:
            view.release()
            del view
        try:
            os.close(write_fd)
        except OSError:
            pass
        _zero_bytearray(payload_buf)
        gc.collect()
    return read_fd


def _validate_http_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SymonOAuthError("API URL must be a valid http:// or https:// URL.")
    return url


def authenticate_symon_session(
    api_url: str,
    email: str,
    password_buf: SecretBuffer,
    *,
    timeout_sec: float = 15.0,
) -> tuple[SecretBuffer, dict[str, Any]]:
    """Authenticate against SymonStack `/api/auth/login` and IMMEDIATELY shred `password_buf`."""
    try:
        base = _validate_http_url(api_url)
    except Exception:
        password_buf.shred()
        raise
    clean_email = email.strip()
    if not clean_email:
        password_buf.shred()
        raise SymonOAuthAuthError("Email is required.")

    body_buf = bytearray()
    try:
        payload = {"email": clean_email, "password": password_buf.reveal_str()}
        body_buf.extend(json.dumps(payload).encode("utf-8"))
    finally:
        # Shred the raw password BEFORE/UPON serializing so the prompt buffer is wiped immediately.
        password_buf.shred()

    req = urllib.request.Request(
        f"{base}/api/auth/login",
        data=bytes(body_buf),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    _zero_bytearray(body_buf)

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
            set_cookies = resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as exc:
        raise SymonOAuthAuthError(f"Authentication failed (HTTP {exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise SymonOAuthAuthError(f"Unable to reach SymonStack API at {base}: {exc.reason}") from exc

    session_token = ""
    for header_val in set_cookies:
        cookie: SimpleCookie = SimpleCookie()
        cookie.load(header_val)
        if "symon_session" in cookie:
            session_token = cookie["symon_session"].value.strip()
            break

    if not session_token:
        raise SymonOAuthAuthError("Login succeeded but no symon_session cookie was returned.")

    try:
        meta = json.loads(raw_resp)
    except json.JSONDecodeError:
        meta = {}
    raw_user = meta.get("user") if isinstance(meta, dict) else None
    user_info: dict[str, Any] = dict(raw_user) if isinstance(raw_user, dict) else {}
    return SecretBuffer(session_token), user_info


def make_session_revoker(api_url: str, session_buf: SecretBuffer) -> Callable[[], None]:
    """Create a zero-arg callback that logs out `session_buf` and shreds its copy."""
    revoke_copy = SecretBuffer(session_buf.reveal_bytes())

    def _revoke() -> None:
        try:
            revoke_symon_session(api_url, revoke_copy.reveal_str())
        finally:
            revoke_copy.shred()

    return _revoke


def revoke_symon_session(
    api_url: str,
    session_token: str,
    *,
    timeout_sec: float = 10.0,
) -> bool:
    """Actively revoke an ephemeral SymonStack session via `POST /api/auth/logout`."""
    if not session_token.strip():
        return False
    base = _validate_http_url(api_url)
    req = urllib.request.Request(
        f"{base}/api/auth/logout",
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "Cookie": f"symon_session={session_token.strip()}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return int(resp.status) < 400
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def default_broker_socket_path() -> Path:
    """Return the RAM-only tmpfs broker socket path under `$XDG_RUNTIME_DIR`."""
    explicit = os.environ.get(SYMONOAUTH_SOCKET_ENV, "").strip()
    if explicit:
        return Path(explicit)
    uid = os.getuid()
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    base = Path(runtime_dir) if runtime_dir and Path(runtime_dir).is_dir() else Path("/tmp")
    return base / f"symonoauth-{uid}" / "broker.sock"


def _peer_uid_matches(conn: socket.socket) -> bool:
    if not sys.platform.startswith("linux"):
        return True
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, _SO_PEERCRED, struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", creds)
        return int(uid) == os.getuid()
    except OSError:
        return False


class SymonOAuthBroker:
    """RAM-only `AF_UNIX` (`0600`, `SO_PEERCRED`) broker serving ephemeral credentials."""

    def __init__(
        self,
        vault: SymonOAuthVault,
        *,
        socket_path: Path | None = None,
        ttl_sec: int = DEFAULT_BROKER_TTL_SEC,
    ) -> None:
        self.vault = vault
        self.socket_path = Path(socket_path or default_broker_socket_path())
        self.ttl_sec = max(MIN_BROKER_TTL_SEC, min(int(ttl_sec), MAX_BROKER_TTL_SEC))
        self._stop_event = threading.Event()
        self._done_event = threading.Event()
        self._shred_lock = threading.Lock()
        self._server_sock: socket.socket | None = None
        self._serve_thread: threading.Thread | None = None
        self._watchdog_thread: threading.Thread | None = None

    def start(self) -> Path:
        harden_process_memory()
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.socket_path.parent, 0o700)
        if self.socket_path.exists():
            self.socket_path.unlink()

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            old_umask = os.umask(0o177)
            try:
                sock.bind(str(self.socket_path))
            finally:
                os.umask(old_umask)
            os.chmod(self.socket_path, 0o600)
            sock.listen(16)
            sock.settimeout(0.5)
        except Exception:
            sock.close()
            raise
        self._server_sock = sock

        self._serve_thread = threading.Thread(
            target=self._serve_loop,
            name="symonoauth-broker",
            daemon=True,
        )
        self._watchdog_thread = threading.Thread(
            target=self._ttl_watchdog,
            name="symonoauth-ttl-watchdog",
            daemon=True,
        )
        self._serve_thread.start()
        self._watchdog_thread.start()
        return self.socket_path

    def _ttl_watchdog(self) -> None:
        while not self._stop_event.wait(timeout=1.0):
            if self.vault.is_expired():
                self.shred_and_stop()
                return

    def _serve_loop(self) -> None:
        sock = self._server_sock
        if sock is None:
            return
        while not self._stop_event.is_set():
            try:
                conn, _ = sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                self._handle_conn(conn)

    def _handle_conn(self, conn: socket.socket) -> None:
        conn.settimeout(3.0)
        if not _peer_uid_matches(conn):
            self._send(conn, {"ok": False, "error": "Unauthorized peer UID."})
            return

        raw = bytearray()
        try:
            while len(raw) < _MAX_SOCKET_LINE_BYTES:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                raw.extend(chunk)
                if b"\n" in chunk:
                    break
            req = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            self._send(conn, {"ok": False, "error": "Invalid request."})
            return
        finally:
            _zero_bytearray(raw)

        if not isinstance(req, dict):
            self._send(conn, {"ok": False, "error": "Expected JSON object."})
            return

        op = str(req.get("op") or "").strip().lower()
        if op == "status":
            if self.vault.is_expired():
                self.shred_and_stop()
                self._send(conn, {"ok": False, "active": False, "error": "Session expired and shredded."})
                return
            self._send(
                conn,
                {
                    "ok": True,
                    "active": True,
                    "keys": self.vault.keys(),
                    "ttl_remaining_sec": round(self.vault.ttl_remaining_sec() or 0.0, 1),
                },
            )
            return

        if op == "get":
            key = str(req.get("key") or "").strip()
            if not key:
                self._send(conn, {"ok": False, "error": "Missing key."})
                return
            val = self.vault.get(key)
            if val is None:
                self._send(conn, {"ok": False, "error": "Not available."})
                return
            self._send(conn, {"ok": True, "key": key, "value": val})
            return

        if op == "shred":
            self._stop_event.set()
            self.vault.shred_all()
            self._send(conn, {"ok": True, "shredded": True})
            threading.Thread(target=self.shred_and_stop, daemon=True).start()
            return

        self._send(conn, {"ok": False, "error": f"Unsupported op: {op}"})

    @staticmethod
    def _send(conn: socket.socket, payload: dict[str, Any]) -> None:
        buf = bytearray((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        try:
            conn.sendall(buf)
        except OSError:
            pass
        finally:
            _zero_bytearray(buf)

    def wait(self) -> None:
        while not self._stop_event.wait(timeout=0.5):
            if self.vault.is_expired():
                self.shred_and_stop()
                break
        self._done_event.wait(timeout=10.0)

    def shred_and_stop(self) -> None:
        with self._shred_lock:
            self._stop_event.set()
            self.vault.shred_all()
            sock = self._server_sock
            self._server_sock = None
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            try:
                if self.socket_path.exists():
                    self.socket_path.unlink()
            except OSError:
                pass
            self._done_event.set()


def _broker_rpc(
    request: dict[str, Any],
    *,
    socket_path: Path | None = None,
    timeout_sec: float = 2.0,
) -> dict[str, Any] | None:
    sock_path = Path(socket_path or default_broker_socket_path())
    if not sock_path.exists():
        return None
    raw = bytearray()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout_sec)
            conn.connect(str(sock_path))
            conn.sendall((json.dumps(request) + "\n").encode("utf-8"))
            while len(raw) < _MAX_SOCKET_LINE_BYTES:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                raw.extend(chunk)
                if b"\n" in chunk:
                    break
        decoded = json.loads(raw.decode("utf-8"))
        return decoded if isinstance(decoded, dict) else None
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    finally:
        _zero_bytearray(raw)


def broker_status(*, socket_path: Path | None = None) -> dict[str, Any] | None:
    return _broker_rpc({"op": "status"}, socket_path=socket_path)


def broker_get_secret(key: str, *, socket_path: Path | None = None) -> str | None:
    resp = _broker_rpc({"op": "get", "key": key}, socket_path=socket_path)
    if resp and resp.get("ok") and isinstance(resp.get("value"), str):
        return str(resp["value"])
    return None


def broker_shred(*, socket_path: Path | None = None) -> bool:
    resp = _broker_rpc({"op": "shred"}, socket_path=socket_path)
    return bool(resp and resp.get("ok") and resp.get("shredded"))


_PROCESS_VAULT_LOCK = threading.Lock()
_PROCESS_VAULT: SymonOAuthVault | None = None


def get_process_vault() -> SymonOAuthVault:
    global _PROCESS_VAULT
    with _PROCESS_VAULT_LOCK:
        if _PROCESS_VAULT is None:
            _PROCESS_VAULT = SymonOAuthVault()
            atexit.register(shred_process_vault)
        return _PROCESS_VAULT


def shred_process_vault() -> None:
    global _PROCESS_VAULT
    with _PROCESS_VAULT_LOCK:
        vault = _PROCESS_VAULT
        _PROCESS_VAULT = None
    if vault is not None:
        vault.shred_all()


def get_runtime_secret(
    name: str,
    *,
    allow_broker: bool = True,
    allow_env: bool = True,
    socket_path: Path | None = None,
) -> str:
    """Resolve an ephemeral secret in RAM order: FD pipe -> process vault -> RAM broker -> env."""
    clean_name = name.strip()
    if not clean_name:
        return ""

    vault = get_process_vault()
    vault.ingest_from_env_fd()

    in_vault = vault.get(clean_name)
    if in_vault:
        return in_vault.strip()

    if allow_broker:
        from_broker = broker_get_secret(clean_name, socket_path=socket_path)
        if from_broker:
            return from_broker.strip()

    if allow_env:
        return os.environ.get(clean_name, "").strip()

    return ""
