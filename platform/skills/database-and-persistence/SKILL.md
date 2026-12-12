---
name: database-and-persistence
description: >-
  Design SQLite WAL, PostgreSQL 17, and DuckDB schemas with isolated fixtures and verified WAL hot backups.
license: SymonSaysLLC Proprietary License 1.0
---

# database-and-persistence

## Permissions Required
- **Classification:** Class B/D (temp DBs safe; live DBs read-only/manual approval)

## Verified SymonStack References
- `engine/api/hooks/backup_hook.py`
- `scripts/symon_host_backup.sh`

## Procedure
1. Enable WAL mode, strict foreign keys, indexed lookups, and deterministic migration scripts tested against temporary DB files.
2. Keep customer, billing, and auth SQLite tables in Zone 0 (`engine/api/data/`) untouched during development.
3. Verify snapshot integrity with `PRAGMA quick_check` before archiving.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_backup_and_resilience.py
```
