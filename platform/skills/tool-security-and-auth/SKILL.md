---
name: tool-security-and-auth
description: >-
  Classify integrations across Authorization Classes A–E, isolate credentials, and prevent unauthorized privilege escalation.
license: SymonSaysLLC Proprietary License 1.0
---

# tool-security-and-auth

## Permissions Required
- **Classification:** Class C/D governance

## Verified SymonStack References
- `docs/CAPABILITY-REGISTRY.json`
- `docs/TOOL-AUTHORIZATION-CHECKLIST.md`
- `docs/SECURITY-AND-PERMISSIONS.md`
- `platform/mcp/engineering.env.template`

## Procedure
1. Never hardcode credentials, store `.env`/`.p8`/Stripe keys in Git, or upload secrets via `symoncloud_storage.sh`.
2. Require owner approval before enabling Class C SaaS OAuth plugins or running Class D production/billing operations.
3. Validate CSRF headers, webhook HMAC signatures, and admin RBAC separation continuously.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_admin_route_protection.py
```
