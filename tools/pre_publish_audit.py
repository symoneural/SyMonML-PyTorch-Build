#!/usr/bin/env python3
"""Pre-publish audit: what a `git push` to the PUBLIC origin would publish, checked before it goes.

origin (github.com/symoneural/SyMonML-PyTorch-Build) is public, so anything pushed is published and
may be cached or indexed even if it is later deleted. This audit blocks the push when the outgoing
commits carry:

  * a secret: private keys, Stripe / AWS / GitHub / Slack / Google / Anthropic / OpenAI /
    Hugging Face / Twilio tokens, MinIO credentials;
  * a forbidden file: .env files, key and certificate stores, signing profiles, SQLite databases
    (customer data), engine/api/data/, local Claude settings, model weights, or any file over 10 MB.

It warns (does not block) on generic `password = "..."` style assignments and on email
addresses that are not example/test addresses, because both have legitimate uses in tests.

Scope, by mode:
  default        the commits `git push` would send: @{upstream}..HEAD (origin/main..HEAD fallback)
  --range A..B   any commit range, e.g. to re-audit what was already pushed
  --tree         every tracked file at HEAD (the whole public tree)
Added lines, file paths, file sizes and commit messages are all checked.

A line that must stay (a deliberately fake fixture key, say) can carry `pre-publish-audit: allow`.
Secret values are never printed in full.

Exit: 0 = nothing blocking (warnings may be printed), 1 = blocked, 2 = usage or git error.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from dataclasses import dataclass

MAX_FILE_BYTES = 10 * 1024 * 1024
ALLOW_MARKER = "pre-publish-audit: allow"

# High-confidence secret shapes: any hit blocks.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----")),
    ("Stripe live secret key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{16,}")),
    ("Stripe test secret key", re.compile(r"\b[sr]k_test_[0-9A-Za-z]{20,}")),
    ("Stripe webhook secret", re.compile(r"\bwhsec_[0-9A-Za-z]{20,}")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{36,}|github_pat_[0-9A-Za-z_]{40,})")),
    ("Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[0-9A-Za-z_\-]{20,}")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj-)?[0-9A-Za-z_\-]{32,}")),
    ("Hugging Face token", re.compile(r"\bhf_[0-9A-Za-z]{30,}")),
    ("Twilio API key", re.compile(r"\bSK[0-9a-f]{32}\b")),
    ("MinIO / S3 credential", re.compile(
        r"\b(?:MINIO_ROOT_PASSWORD|MINIO_SECRET_KEY|AWS_SECRET_ACCESS_KEY)\s*[=:]\s*['\"]?(?!\$|<|your|example|changeme)[^\s'\"]{8,}")),
)

# Generic assignments: warn only (tests legitimately use fixture passwords).
GENERIC_SECRET = re.compile(
    r"(?i)\b(?:password|passwd|secret|api[_-]?key|client[_-]?secret|access[_-]?token|auth[_-]?token)\b"
    r"\s*[:=]\s*['\"]([^'\"\s]{8,})['\"]"
)
PLACEHOLDER = re.compile(r"(?i)example|fixture|dummy|placeholder|changeme|redacted|xxxx|your[_-]|<|\$\{|test|fake|sample|stress|audit|qa")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
SAFE_EMAIL = re.compile(r"(?i)@(?:example\.(?:com|org|net|test)|[a-z0-9.-]*\.test|test\.|localhost)|noreply@|no-reply@|users\.noreply\.github\.com")

FORBIDDEN_PATHS: tuple[tuple[str, str], ...] = (
    (".env", "environment file"),
    (".env.*", "environment file"),
    ("*.env", "environment file"),
    ("*.env.*", "environment file"),
    ("*.env.template", "environment template"),
    ("*.pem", "key / certificate file"),
    ("*.key", "key file"),
    ("*.p8", "Apple signing key"),
    ("*.p12", "certificate store"),
    ("*.pfx", "certificate store"),
    ("*.keystore", "keystore"),
    ("*.jks", "keystore"),
    ("*.mobileprovision", "Apple provisioning profile"),
    ("id_rsa*", "SSH key"),
    ("id_ed25519*", "SSH key"),
    ("id_ecdsa*", "SSH key"),
    ("*.sqlite", "SQLite database (customer data)"),
    ("*.sqlite3", "SQLite database (customer data)"),
    ("*.sqlite3-wal", "SQLite database (customer data)"),
    ("*.db", "database file"),
    ("engine/api/data/*", "live engine data directory"),
    (".claude/settings.local.json", "local Claude settings"),
    ("credentials.json", "credentials file"),
    ("*.gguf", "model weights"),
    ("*.safetensors", "model weights"),
    ("*/minio/env", "MinIO credentials"),
)
ALLOWED_PATHS: tuple[str, ...] = ()


@dataclass
class Finding:
    level: str  # "BLOCK" or "WARN"
    where: str
    what: str


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr.decode('utf-8', 'replace').strip()}")
    return out.stdout.decode("utf-8", "replace")  # binary blobs and odd encodings must not crash the audit


def mask(value: str) -> str:
    value = value.strip()
    return f"{value[:4]}…({len(value)} chars)" if len(value) > 4 else "…"


def path_problem(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(path, pat) for pat in ALLOWED_PATHS):
        return None
    for pattern, label in FORBIDDEN_PATHS:
        if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, f"*/{pattern}"):
            return label
    return None


def scan_line(where: str, line: str, findings: list[Finding]) -> None:
    if ALLOW_MARKER in line:
        return
    for label, pattern in SECRET_PATTERNS:
        m = pattern.search(line)
        if m:
            findings.append(Finding("BLOCK", where, f"{label}: {mask(m.group(0))}"))
    m = GENERIC_SECRET.search(line)
    if m and not PLACEHOLDER.search(m.group(1)):
        findings.append(Finding("WARN", where, f"hard-coded secret-like value: {mask(m.group(1))}"))
    for email in EMAIL.findall(line):
        if not SAFE_EMAIL.search(email):
            findings.append(Finding("WARN", where, f"email address: {email}"))


def default_range() -> str:
    for upstream in ("@{upstream}", "origin/main"):
        try:
            git("rev-parse", "--verify", "--quiet", upstream)
            return f"{upstream}..HEAD"
        except RuntimeError:
            continue
    raise RuntimeError("no upstream branch and no origin/main: pass --range")


def audit_range(rng: str, findings: list[Finding]) -> int:
    commits = [c for c in git("rev-list", rng).split() if c]
    for sha in commits:
        for i, line in enumerate(git("log", "-1", "--format=%B", sha).splitlines(), 1):
            scan_line(f"commit {sha[:7]} message line {i}", line, findings)
    changed = [p for p in git("diff", "--name-only", "--diff-filter=ACMR", rng).splitlines() if p]
    for path in changed:
        problem = path_problem(path)
        if problem:
            findings.append(Finding("BLOCK", path, f"forbidden file: {problem}"))
        check_size(path, "HEAD", findings)
    current_file = ""
    new_line_no = 0
    for raw in git("diff", "-U0", "--no-color", "--no-ext-diff", rng).splitlines():
        if raw.startswith("+++ "):
            current_file = raw[6:] if raw.startswith("+++ b/") else raw[4:]
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            new_line_no = int(m.group(1)) if m else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            scan_line(f"{current_file}:{new_line_no}", raw[1:], findings)
            new_line_no += 1
    return len(commits)


def check_size(path: str, rev: str, findings: list[Finding]) -> None:
    try:
        size = int(git("cat-file", "-s", f"{rev}:{path}").strip())
    except (RuntimeError, ValueError):
        return
    if size > MAX_FILE_BYTES:
        findings.append(Finding("BLOCK", path, f"file is {size / 1048576:.1f} MB (limit {MAX_FILE_BYTES // 1048576} MB)"))


def audit_tree(findings: list[Finding]) -> int:
    files = [p for p in git("ls-files").splitlines() if p]
    for path in files:
        problem = path_problem(path)
        if problem:
            findings.append(Finding("BLOCK", path, f"forbidden file: {problem}"))
        check_size(path, "HEAD", findings)
        try:
            text = git("show", f"HEAD:{path}")
        except RuntimeError:
            continue
        if "\x00" in text[:8192]:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            scan_line(f"{path}:{i}", line, findings)
    return len(files)


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit what a push to the public origin would publish.")
    ap.add_argument("--range", dest="rng", default="", help="commit range, e.g. origin/main..HEAD")
    ap.add_argument("--tree", action="store_true", help="audit every tracked file at HEAD")
    ap.add_argument("--quiet-warnings", action="store_true", help="print blocking findings only")
    args = ap.parse_args()

    findings: list[Finding] = []
    try:
        if args.tree:
            scope = f"tree at HEAD ({audit_tree(findings)} tracked files)"
        else:
            rng = args.rng or default_range()
            scope = f"{rng} ({audit_range(rng, findings)} commits)"
    except RuntimeError as exc:
        print(f"pre-publish-audit: {exc}", file=sys.stderr)
        return 2

    blocks = [f for f in findings if f.level == "BLOCK"]
    warns = [f for f in findings if f.level == "WARN"]
    print(f"pre-publish-audit: {scope}")
    for f in blocks + ([] if args.quiet_warnings else warns):
        print(f"  {f.level:5s} {f.where}: {f.what}")
    print(f"pre-publish-audit: {len(blocks)} blocking, {len(warns)} warning(s) -> {'BLOCKED' if blocks else 'OK to push'}")
    return 1 if blocks else 0


if __name__ == "__main__":
    sys.exit(main())
