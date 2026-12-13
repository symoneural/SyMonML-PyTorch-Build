---
name: docs-and-reproducibility
description: >-
  Maintain accurate, non-duplicated documentation, runbooks, locked dependencies, and verified GitHub checkpoints.
license: SymonSaysLLC Proprietary License 1.0
---

# docs-and-reproducibility

## Permissions Required
- **Classification:** Class A (docs & repo metadata)

## Verified SymonStack References
- `AGENTS.md`
- `.agents/rules/architecture.md`
- `.agents/rules/git-checkpoints.md`
- `.agents/skills/symoneural-progressive-development/SKILL.md`
- `docs/ARCHITECTURAL-COVERAGE-REGISTER.md`
- `docs/EXECUTIVE-DASHBOARD.md`
- `RELEASE-NOTES.md`
- `PROJECT-MAP.md`

## Procedure
1. Update single authoritative specs (`EXECUTIVE-DASHBOARD.md`, `ARCHITECTURAL-COVERAGE-REGISTER.md`, `CAPABILITY-REGISTRY.json`) instead of spawning redundant summaries.
2. Record only directly observed versions, SHA-256 hashes, timings, and test outputs; clearly mark `[Estimate]` and `[Proposal]` items.
3. Commit each coherent development task locally per `.agents/rules/git-checkpoints.md` and push fast-forward verified checkpoints to GitHub only during approved release/validation.

## Verification Step
```bash
python3 /home/google/SymonStack/platform/registry/build_platform_catalog.py
```
