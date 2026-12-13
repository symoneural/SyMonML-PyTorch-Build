---
name: api-creation-and-integration
description: >-
  Design and implement idempotent FastAPI/Flask endpoints with OpenAPI schemas, auth guards, and atomic metering.
license: SymonSaysLLC Proprietary License 1.0
---

# api-creation-and-integration

## Permissions Required
- **Classification:** Class A/B (local API code + isolated unittest DB)

## Verified SymonStack References
- `engine/api/app.py`
- `engine/api/hooks/auth_hook.py`
- `engine/api/hooks/billing_hook.py`
- `.agents/skills/symoneural-architecture/SKILL.md`

## Procedure
1. Enforce `Depends(require_logged_in_user)` / `require_logged_in_admin` / `require_admin_auth` and input Pydantic `Field` limits.
2. Use atomic `billing_hook.reserve_tokens` / `settle_reservation` / `release_reservation` and `idempotency_key` for metered actions.
3. Mount cohesive `APIRouter` modules rather than appending unrelated endpoints inline into `engine/api/app.py`, preserving wire contracts and zone isolation.
4. Normalize client SDK compatibility aliases cleanly in request models and verify via `TestClient` tests.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_billing_and_metering.py
```
