---
name: security-audit-and-maintenance
description: >-
  Continuously audit host hardening, dependencies, secret hygiene, licensing compliance, and system resource limits.
license: SymonSaysLLC Proprietary License 1.0
---

# security-audit-and-maintenance

## Permissions Required
- **Classification:** Class B/D (audit read-only safe; remediation changes require approval)

## Verified SymonStack References
- `docs/HOST-SECURITY-AUDIT-2026-12-12.md`
- `docs/SECURITY-AND-PERMISSIONS.md`
- `scripts/engineering_preflight.py`

## Procedure
1. Run `scripts/engineering_preflight.py` and verify SymonCloud secret denylist (`tests/test_symoncloud_storage.py`) regularly.
2. Validate license provenance (`placement-triage` / `copyleft-trace`) before importing upstream repos or binaries.
3. Escalate host SSH, sudoers, firewall, Caddy, or secret rotations exclusively for explicit manual approval.

## Verification Step
```bash
python3 /home/google/SymonStack/scripts/engineering_preflight.py --json
```
