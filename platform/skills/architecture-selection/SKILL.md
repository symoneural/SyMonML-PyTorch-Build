---
name: architecture-selection
description: >-
  Select the simplest proven runtime, transport, and data architecture reusing SymonStack core services.
license: SymonSaysLLC Proprietary License 1.0
---

# architecture-selection

## Permissions Required
- **Classification:** Class A/B (read-only analysis)

## Verified SymonStack References
- `docs/ARCHITECTURE.md`
- `docs/ARCHITECTURAL-COVERAGE-REGISTER.md`
- `docs/STDIO-VS-HTTP-BENCHMARK.md`
- `platform/factory/component-registry.json`
- `.agents/skills/symoneural-architecture/SKILL.md`
- `.agents/skills/symoneural-progressive-development/SKILL.md`

## Procedure
1. Prefer SymonStack's shared FastAPI/UDS core (`engine/api/app.py`) over spawning duplicate auth, billing, or inference backends.
2. Choose transport by boundary: `stdio` or `AF_UNIX` `0600` (`symon-api.sock`) for local IPC; FastAPI HTTPS over Caddy for network clients (`bridges/sdks/README.md`).
3. Establish permanent layer placement, acyclic zone dependencies, and decomposition boundaries using `.agents/rules/architecture.md`, `.agents/skills/symoneural-architecture/SKILL.md`, and `.agents/skills/symoneural-progressive-development/SKILL.md`.
4. Confirm license compatibility via `~/.agents/skills/placement-triage/SKILL.md` (`SymonSayDistribute` proprietary default).

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_multi_sdk_and_transport.py
```
