---
name: existing-source-reuse
description: >-
  Locate reusable SymonStack, SymonKit, Symon Studio, and SymonCloud modules before writing new code.
license: SymonSaysLLC Proprietary License 1.0
---

# existing-source-reuse

## Permissions Required
- **Classification:** Class A/B (GitHub MCP / local read-only)

## Verified SymonStack References
- `PROJECT-MAP.md`
- `docs/ARCHITECTURAL-COVERAGE-REGISTER.md`
- `portal/app/apple/SymonKit`
- `bridges/sdks/`
- `docs/CAPABILITY-REGISTRY.json`

## Procedure
1. Inventory `portal/app/apple/SymonKit`, `bridges/sdks/{python,ts,rs,swift}`, `engine/app/`, and `SyMoNSaYsLLC/symon-studio` first.
2. Establish permanent ownership in `docs/ARCHITECTURAL-COVERAGE-REGISTER.md` before adding new modules and tag any transitional bridge `TEMP-SCAFFOLD`.
3. Check `/home/google/SymonBuilds/.symoncloud-catalog.json` or `bash scripts/symoncloud_storage.sh catalog` for existing packaged builds.
4. Reuse existing React components (`portal/web/src/components/`) and auth/billing hooks instead of cloning utilities.

## Verification Step
```bash
bash /home/google/SymonStack/scripts/symoncloud_storage.sh catalog
```
