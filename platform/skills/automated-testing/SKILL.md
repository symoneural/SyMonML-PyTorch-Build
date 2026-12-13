---
name: automated-testing
description: >-
  Write and run comprehensive Python unittest, Swift Test, Cargo, and Node test suites with zero relaxed assertions.
license: SymonSaysLLC Proprietary License 1.0
---

# automated-testing

## Permissions Required
- **Classification:** Class A (local test execution)

## Verified SymonStack References
- `Makefile`
- `tests/`
- `scripts/test-preflight.sh`
- `.agents/skills/symoneural-architecture/SKILL.md`

## Procedure
1. Run `.venv/bin/python -m unittest` suites for touched backend components using temporary SQLite dirs.
2. Run native SDK suites (`cargo test --release`, `node --experimental-strip-types --test`, `swift test`, `test_python_sdk.py`).
3. Treat functional tests as necessary but insufficient alone: confirm architectural placement, scaffolding cleanup, and `tests/test_architecture_governance.py` before acceptance.
4. Re-run impacted checks after every final edit and report exact passing/failing counts truthfully.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_symoncloud_storage.py
```
