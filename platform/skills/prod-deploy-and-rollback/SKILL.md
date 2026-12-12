---
name: prod-deploy-and-rollback
description: >-
  Safely promote verified code using `deploy-react-flask.sh` trainer isolation checks, health probes, and instant rollback.
license: SymonSaysLLC Proprietary License 1.0
---

# prod-deploy-and-rollback

## Permissions Required
- **Classification:** Class D (explicit approval before live prod changes)

## Verified SymonStack References
- `scripts/deploy-react-flask.sh`
- `scripts/rollback-react-flask.sh`
- `scripts/test-preflight.sh`

## Procedure
1. Verify `bash scripts/deploy-react-flask.sh --dry-run` passes preflight with zero in-cgroup trainer collisions.
2. Confirm post-deploy `/health` 200 OK, canonical routes, 0 guest routes, and active SQLite WAL hot backups (`/MinIO/symon-db-backups/`).
3. Retain `.deploy-backup/<ts>` snapshot and documented rollback command immediately after promotion.

## Verification Step
```bash
bash /home/google/SymonStack/scripts/deploy-react-flask.sh --dry-run && bash /home/google/SymonStack/scripts/test-preflight.sh
```
