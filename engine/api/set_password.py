#!/usr/bin/env python3
"""
engine/api/set_password.py — First-Time Password & One-Time Invite CLI
======================================================================
Run locally in your Linux terminal so passwords NEVER travel over the internet
or appear in shell history:

  # Set password interactively (masked prompt) for an allowlisted account:
  ~/SymonStack/.venv/bin/python ~/SymonStack/engine/api/set_password.py gmcdonald@symoneural.com
  ~/SymonStack/.venv/bin/python ~/SymonStack/engine/api/set_password.py symonsayadmin@symoneural.com

  # Or generate a single-use 30-minute browser setup link for /administration:
  ~/SymonStack/.venv/bin/python ~/SymonStack/engine/api/set_password.py --invite gmcdonald@symoneural.com

  # List allowlisted users and whether their password has been set:
  ~/SymonStack/.venv/bin/python ~/SymonStack/engine/api/set_password.py --list
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

_STACK_ROOT = str(Path(__file__).resolve().parents[2])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from engine.api.hooks.auth_hook import AuthAccessHook, MIN_PASSWORD_LEN


def main() -> None:
    parser = argparse.ArgumentParser(description="Set initial SyMoNeuRaL user password or generate a setup link.")
    parser.add_argument("email", nargs="?", help="Allowlisted email (e.g. gmcdonald@symoneural.com)")
    parser.add_argument("--invite", action="store_true", help="Generate a 30-minute one-time browser setup link instead")
    parser.add_argument("--list", action="store_true", help="List all accounts and password status")
    parser.add_argument("--origin", default="https://symoneural.com", help="Public origin for printed invite URLs")
    args = parser.parse_args()

    auth = AuthAccessHook()

    if args.list:
        print(f"Auth DB: {auth.db_path}")
        print(f"{'ID':<4} {'EMAIL':<34} {'ROLE':<8} {'ACTIVE':<8} {'PASSWORD'}")
        print("-" * 72)
        for u in auth.list_users():
            pw_state = "SET" if u["has_password"] else "NOT SET (blocked until set)"
            print(f"{u['id']:<4} {u['email']:<34} {u['role']:<8} {str(u['active']):<8} {pw_state}")
        return

    if not args.email:
        parser.error("Provide an email address (or --list).")

    if args.invite:
        inv = auth.create_invite_token(args.email)
        origin = args.origin.rstrip("/")
        print("=" * 72)
        print(f"One-time setup link for {inv['email']} (expires {inv['expires_utc']}):")
        print(f"  Public : {origin}{inv['setup_path']}")
        print(f"  Local  : http://127.0.0.1:8000{inv['setup_path']}")
        print("=" * 72)
        return

    print(f"Setting password for {args.email} (minimum {MIN_PASSWORD_LEN} characters)...")
    while True:
        pw1 = getpass.getpass("New password: ")
        if len(pw1) < MIN_PASSWORD_LEN:
            print(f"Password must be at least {MIN_PASSWORD_LEN} characters (you entered {len(pw1)}). Try again.")
            continue
        pw2 = getpass.getpass("Confirm password: ")
        if pw1 != pw2:
            print("Passwords do not match. Try again.")
            continue
        break
    try:
        res = auth.set_password_for_email(args.email, pw1)
        print(f"[OK] Password saved (scrypt) for {res['email']} ({res['role']}) at {res['password_updated_utc']}.")
    except (KeyError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
