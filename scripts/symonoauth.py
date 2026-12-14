#!/usr/bin/env python3
"""SymonOAuth CLI — Zero-Disk Authenticate-and-Shred Custom Runtime.

Subcommands:
  ui       Launch the native PyQt6 KRunner-replacing desktop overlay
  session  Prompt credentials on TTY, authenticate, shred inputs, run RAM-only broker
  exec     Prompt/authenticate, hand secrets via one-shot pipe FD (`SYMONOAUTH_FD`), shred & run command
  status   Show live RAM broker status (key names & TTL only — never secret values)
  shred    Immediately revoke sessions, zero RAM buffers, and unlink tmpfs socket
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parent.parent
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

from shared.auth.symonoauth import (
    DEFAULT_BROKER_TTL_SEC,
    SYMONOAUTH_FD_ENV,
    SecretBuffer,
    SymonOAuthAuthError,
    SymonOAuthBroker,
    SymonOAuthError,
    SymonOAuthVault,
    authenticate_symon_session,
    broker_shred,
    broker_status,
    harden_process_memory,
    revoke_symon_session,
    write_payload_pipe,
)

DEFAULT_API_URL = "http://127.0.0.1:8000"


def _prompt_secret_buffer(prompt: str) -> SecretBuffer:
    raw = getpass.getpass(prompt)
    return SecretBuffer(raw.strip())


def _cmd_ui(args: argparse.Namespace) -> int:
    harden_process_memory()
    ui_script = STACK_ROOT / "portal" / "app" / "linux" / "symonoauth" / "app.py"
    py = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else sys.executable
    cmd = [py, str(ui_script), "--api-url", args.api_url, "--ttl", str(args.ttl)]
    if args.socket:
        cmd.extend(["--socket", args.socket])
    return subprocess.call(cmd)


def _cmd_session(args: argparse.Namespace) -> int:
    harden_process_memory()
    vault = SymonOAuthVault(ttl_sec=args.ttl)
    socket_path = Path(args.socket) if args.socket else None

    try:
        if not args.no_login:
            email = input("SymonStack email: ").strip()
            pw_buf = _prompt_secret_buffer("SymonStack password (masked, shredded after auth): ")
            session_buf, user_info = authenticate_symon_session(args.api_url, email, pw_buf)
            # Raw password buffer is already zeroized inside authenticate_symon_session().
            session_copy_for_revoke = SecretBuffer(session_buf.reveal_bytes())
            vault.set_secret("SYMON_SESSION_COOKIE", session_buf)
            vault.add_revoke_callback(
                lambda: (
                    revoke_symon_session(args.api_url, session_copy_for_revoke.reveal_str()),
                    session_copy_for_revoke.shred(),
                )
            )
            who = user_info.get("email") or email
            print(f"[symonoauth] Authenticated {who}; raw password shredded from RAM.")

        for key_name in args.keys:
            clean_key = key_name.strip()
            if not clean_key:
                continue
            val_buf = _prompt_secret_buffer(f"{clean_key} (masked, RAM-only, blank to skip): ")
            if val_buf.reveal_bytes():
                vault.set_secret(clean_key, val_buf)
            else:
                val_buf.shred()

        if not vault.keys():
            sys.stderr.write("[symonoauth] No credentials loaded; nothing started.\n")
            vault.shred_all()
            return 2

        broker = SymonOAuthBroker(vault, socket_path=socket_path, ttl_sec=args.ttl)
        sock_path = broker.start()
        print(
            f"[symonoauth] RAM-only broker active at {sock_path} "
            f"(keys={vault.keys()}, ttl={args.ttl}s). Press Ctrl+C or run `symonoauth.py shred` to wipe."
        )

        def _on_signal(_signum: int, _frame: object) -> None:
            broker.shred_and_stop()

        signal.signal(signal.SIGINT, _on_signal)
        signal.signal(signal.SIGTERM, _on_signal)
        broker.wait()
        print("[symonoauth] Session revoked and RAM buffers shredded.")
        return 0
    except (SymonOAuthAuthError, SymonOAuthError, KeyboardInterrupt) as exc:
        vault.shred_all()
        if isinstance(exc, KeyboardInterrupt):
            print("\n[symonoauth] Interrupted — shredded all buffers.")
            return 130
        sys.stderr.write(f"[symonoauth] ERROR: {exc}\n")
        return 1


def _cmd_exec(args: argparse.Namespace) -> int:
    harden_process_memory()
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        sys.stderr.write("[symonoauth] ERROR: Provide a command after `--`.\n")
        return 2

    secrets_map: dict[str, str] = {}
    session_for_revoke: SecretBuffer | None = None
    try:
        if args.login:
            email = input("SymonStack email: ").strip()
            pw_buf = _prompt_secret_buffer("SymonStack password (masked, shredded after auth): ")
            session_buf, _user = authenticate_symon_session(args.api_url, email, pw_buf)
            session_for_revoke = SecretBuffer(session_buf.reveal_bytes())
            secrets_map["SYMON_SESSION_COOKIE"] = session_buf.reveal_str()
            session_buf.shred()

        for key_name in args.keys:
            clean_key = key_name.strip()
            if not clean_key:
                continue
            val_buf = _prompt_secret_buffer(f"{clean_key} (masked, pipe-only, blank to skip): ")
            val = val_buf.reveal_str()
            val_buf.shred()
            if val:
                secrets_map[clean_key] = val

        read_fd = write_payload_pipe(secrets_map)
        secrets_map.clear()

        child_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DATABASE_URL", "OPENAI_API_KEY", "SYMON_API_TOKEN", "SYMON_SESSION_COOKIE")
        }
        child_env[SYMONOAUTH_FD_ENV] = str(read_fd)
        try:
            proc = subprocess.Popen(command, env=child_env, pass_fds=(read_fd,))
        finally:
            try:
                os.close(read_fd)
            except OSError:
                pass
        return int(proc.wait())
    except (SymonOAuthAuthError, SymonOAuthError, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt):
            return 130
        sys.stderr.write(f"[symonoauth] ERROR: {exc}\n")
        return 1
    finally:
        secrets_map.clear()
        if session_for_revoke is not None:
            try:
                revoke_symon_session(args.api_url, session_for_revoke.reveal_str())
            finally:
                session_for_revoke.shred()


def _cmd_status(args: argparse.Namespace) -> int:
    socket_path = Path(args.socket) if args.socket else None
    info = broker_status(socket_path=socket_path)
    if not info:
        print(json.dumps({"ok": False, "active": False, "detail": "No active SymonOAuth RAM broker."}, indent=2))
        return 1
    print(json.dumps(info, indent=2))
    return 0 if info.get("active") else 1


def _cmd_shred(args: argparse.Namespace) -> int:
    socket_path = Path(args.socket) if args.socket else None
    ok = broker_shred(socket_path=socket_path)
    if ok:
        print("[symonoauth] Shredded active RAM session and revoked server session.")
        return 0
    print("[symonoauth] No active RAM session broker running (already clean).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="symonoauth",
        description="SymonOAuth zero-disk authenticate-and-shred runtime.",
    )
    parser.add_argument("--socket", default="", help="Override tmpfs AF_UNIX broker socket path.")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_ui = sub.add_parser("ui", help="Launch PyQt6 KRunner-replacing desktop overlay.")
    p_ui.add_argument("--api-url", default=os.environ.get("SYMON_API_URL", DEFAULT_API_URL))
    p_ui.add_argument("--ttl", type=int, default=DEFAULT_BROKER_TTL_SEC)
    p_ui.set_defaults(func=_cmd_ui)

    p_sess = sub.add_parser("session", help="Interactive terminal login + RAM-only broker.")
    p_sess.add_argument("--api-url", default=os.environ.get("SYMON_API_URL", DEFAULT_API_URL))
    p_sess.add_argument("--ttl", type=int, default=DEFAULT_BROKER_TTL_SEC)
    p_sess.add_argument("--no-login", action="store_true", help="Skip SymonStack login prompt.")
    p_sess.add_argument(
        "--key",
        dest="keys",
        action="append",
        default=[],
        help="Additional masked secret key to hold in RAM only (repeatable, e.g. --key DATABASE_URL --key OPENAI_API_KEY).",
    )
    p_sess.set_defaults(func=_cmd_session)

    p_exec = sub.add_parser("exec", help="Run a command with one-shot in-memory pipe FD secrets.")
    p_exec.add_argument("--api-url", default=os.environ.get("SYMON_API_URL", DEFAULT_API_URL))
    p_exec.add_argument("--login", action="store_true", help="Authenticate SymonStack login & pass session cookie.")
    p_exec.add_argument(
        "--key",
        dest="keys",
        action="append",
        default=[],
        help="Secret name to prompt masked and hand over SYMONOAUTH_FD (repeatable).",
    )
    p_exec.add_argument("command", nargs=argparse.REMAINDER)
    p_exec.set_defaults(func=_cmd_exec)

    p_stat = sub.add_parser("status", help="Inspect active RAM broker status (never reveals values).")
    p_stat.set_defaults(func=_cmd_status)

    p_shred = sub.add_parser("shred", help="Revoke and zeroize the active RAM broker immediately.")
    p_shred.set_defaults(func=_cmd_shred)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
