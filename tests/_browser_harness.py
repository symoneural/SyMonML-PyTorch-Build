#!/usr/bin/env python3
"""Shared headless Chromium, Vite fixture build, HTTP, and CDP test harness."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable


def find_chromium() -> str | None:
    """Locate an installed Chromium or Google Chrome executable."""
    for candidate in (
        "chromium",
        "chromium-browser",
        "google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/google-chrome",
        "/opt/chromium.org/chromium/chrome",
    ):
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found:
            return found
    return None


def free_port() -> int:
    """Reserve an ephemeral localhost TCP port number for a test worker."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """HTTP handler that stops at 30x redirects for explicit assertion."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_raw(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], str]:
    """Send a JSON/text HTTP request and return (status, headers, raw_body)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None and "Content-Type" not in hdrs:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8", errors="replace")


def http_json(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 8.0,
) -> tuple[int, dict[str, Any]]:
    """Send an HTTP request and parse JSON safely into (status, payload)."""
    status, _, raw = http_raw(opener, method, url, body=payload, timeout=timeout)
    try:
        return status, json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return status, {"raw": raw[:300]}


def build_vite_bundle(repo_root: Path, out_dir: Path, timeout: float = 60.0) -> tuple[bool, Path, str]:
    """Build portal/web into a disposable directory when local vite binary exists."""
    local_nm = repo_root / "portal" / "web" / "node_modules"
    temp_symlink_created = False
    if not (local_nm / ".bin" / "vite").is_file() and not local_nm.exists():
        for cand_root in (repo_root.parent.parent if repo_root.parent.name == ".worktrees" else repo_root, Path("/home/google/SymonStack")):
            cand_nm = cand_root / "portal" / "web" / "node_modules"
            if (cand_nm / ".bin" / "vite").is_file():
                os.symlink(cand_nm, local_nm)
                temp_symlink_created = True
                break
    vite_bin = local_nm / ".bin" / "vite"
    if not vite_bin.is_file():
        return False, repo_root / "portal" / "web" / "dist", "Vite binary missing"
    try:
        build = subprocess.run(
            [str(vite_bin), "build", str(repo_root / "portal" / "web"), "--outDir", str(out_dir), "--emptyOutDir"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if build.returncode != 0:
            raise RuntimeError(f"Vite build failed:\n{build.stdout}\n{build.stderr}")
        return True, out_dir, ""
    finally:
        if temp_symlink_created and local_nm.is_symlink():
            local_nm.unlink()


def ensure_test_web_dist(repo_root: Path, fallback_out_dir: Path, timeout: float = 60.0) -> Path:
    """Return an existing dist bundle or build into `fallback_out_dir` without touching live dist.

    SYMON_TEST_WEB_DIST points the browser suites at a pre-deploy build instead of the live bundle.
    """
    override = os.environ.get("SYMON_TEST_WEB_DIST", "").strip()
    if override and (Path(override) / "index.html").is_file():
        return Path(override)
    live_dist = repo_root / "portal" / "web" / "dist"
    if (live_dist / "index.html").is_file():
        return live_dist
    built, dist_path, msg = build_vite_bundle(repo_root, fallback_out_dir, timeout=timeout)
    if not built:
        raise RuntimeError(f"{msg}; cannot verify web portal without compiled dist")
    return dist_path


def launch_headless_chromium(chromium_bin: str, cdp_port: int, user_data_dir: Path | str) -> subprocess.Popen:
    """Start headless Chromium isolated from display servers and keychains."""
    chrome_env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    return subprocess.Popen(
        [
            chromium_bin,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dbus",
            "--password-store=basic",
            "--use-mock-keychain",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--disable-extensions",
            "--disable-background-networking",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={user_data_dir}",
            "about:blank",
        ],
        env=chrome_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_for_endpoints(
    urls: list[str],
    timeout: float = 15.0,
    on_timeout: Callable[[], None] | None = None,
    error_message: str = "Disposable test endpoints failed to start.",
) -> None:
    """Poll HTTP endpoints until all respond or fail cleanly."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            for url in urls:
                urllib.request.urlopen(url, timeout=1).read()
            return
        except Exception:
            time.sleep(0.15)
    if on_timeout is not None:
        on_timeout()
    raise RuntimeError(error_message)


def terminate_procs(*procs: subprocess.Popen | None, timeout: float = 3.0) -> None:
    """Terminate subprocess fixtures cleanly without leaking processes."""
    for proc in procs:
        if proc is None:
            continue
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except Exception:
            proc.kill()


def cleanup_dirs(*dirs: Path | str | None) -> None:
    """Remove temporary test directories best-effort."""
    for path in dirs:
        if path:
            shutil.rmtree(path, ignore_errors=True)


class AsyncCDPClient:
    """Background-reader Chrome DevTools Protocol client for concurrent page assertions."""

    def __init__(self, ws: Any, call_timeout: float = 20.0) -> None:
        self.ws = ws
        self.call_timeout = call_timeout
        self.seq = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.events: list[dict[str, Any]] = []
        self._reader_task = asyncio.create_task(self._reader())

    async def _reader(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self.pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                else:
                    self.events.append(msg)
        except Exception:
            pass

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.seq += 1
        cid = self.seq
        fut = asyncio.get_running_loop().create_future()
        self.pending[cid] = fut
        await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        res = await asyncio.wait_for(fut, timeout=self.call_timeout)
        if "error" in res:
            raise RuntimeError(f"CDP {method} error: {res['error']}")
        return res.get("result", {})

    async def eval(self, expr: str) -> Any:
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def wait_for(self, js_cond: str, timeout: float = 8.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if await self.eval(js_cond):
                return
            await asyncio.sleep(0.1)
        raise AssertionError(f"Timed out waiting for JS condition: {js_cond}")

    async def close(self) -> None:
        self._reader_task.cancel()


async def open_cdp_page(
    cdp_port: int,
    url: str,
    width: int = 1280,
    height: int = 900,
    mobile: bool = False,
    call_timeout: float = 20.0,
) -> tuple[Any, AsyncCDPClient, str]:
    """Open a new Chromium tab, enable Runtime/Network + device emulation, and wait for load."""
    import websockets

    req = urllib.request.Request(
        f"http://127.0.0.1:{cdp_port}/json/new?{urllib.parse.quote(url, safe=':/?=&')}",
        method="PUT",
    )
    info = json.loads(urllib.request.urlopen(req, timeout=5).read())
    ws = await websockets.connect(info["webSocketDebuggerUrl"], max_size=10_000_000)
    cdp = AsyncCDPClient(ws, call_timeout=call_timeout)
    await cdp.call("Runtime.enable")
    await cdp.call("Network.enable")
    await cdp.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
    )
    await cdp.wait_for("document.readyState === 'complete'")
    await asyncio.sleep(0.35)
    return ws, cdp, info["id"]


async def open_private_cdp_page(cdp_port: int, url: str, width: int = 390, height: int = 844, mobile: bool = True):
    """Open `url` in a fresh, isolated browser context (no cookies or storage): a private window."""
    import websockets

    version = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/version", timeout=5).read())
    bws = await websockets.connect(version["webSocketDebuggerUrl"], max_size=10_000_000)
    browser = AsyncCDPClient(bws, call_timeout=20.0)
    context_id = (await browser.call("Target.createBrowserContext", {"disposeOnDetach": True}))["browserContextId"]
    target_id = (await browser.call("Target.createTarget", {"url": "about:blank", "browserContextId": context_id}))["targetId"]
    ws = await websockets.connect(f"ws://127.0.0.1:{cdp_port}/devtools/page/{target_id}", max_size=10_000_000)
    cdp = AsyncCDPClient(ws, call_timeout=20.0)
    await cdp.call("Runtime.enable")
    await cdp.call("Network.enable")
    await cdp.call("Emulation.setDeviceMetricsOverride",
                   {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile})
    await cdp.call("Page.navigate", {"url": url})
    await asyncio.sleep(0.3)
    await cdp.wait_for("document.readyState === 'complete'")

    async def close() -> None:
        await cdp.close()
        await ws.close()
        try:
            await browser.call("Target.disposeBrowserContext", {"browserContextId": context_id})
        finally:
            await browser.close()
            await bws.close()

    return cdp, close


async def close_cdp_page(cdp_port: int, ws: Any, cdp: AsyncCDPClient, target_id: str) -> None:
    """Shut down a CDP tab and clean up its websocket cleanly."""
    await cdp.close()
    await ws.close()
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/close/{target_id}", timeout=2).read()
    except Exception:
        pass
