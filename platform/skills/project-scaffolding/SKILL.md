---
name: project-scaffolding
description: >-
  Scaffold isolated application workspaces cleanly from platform/factory/archetypes.json templates.
license: SymonSaysLLC Proprietary License 1.0
---

# project-scaffolding

## Permissions Required
- **Classification:** Class A/B (isolated worktree / scratch dir)

## Verified SymonStack References
- `platform/factory/archetypes.json`
- `platform/factory/component-registry.json`

## Procedure
1. Run `bash /home/google/SymonStack/scripts/symoncloud_storage.sh guard --needed-gb 5` before creating a workspace.
2. Instantiate inside an isolated worktree or `/home/google/SymonBuilds/` using the matching archetype manifest.
3. Bind existing `SymonKit`, TypeScript, Rust, or Python SDK clients cleanly to shared SymonStack endpoints.

## Verification Step
```bash
python3 /home/google/SymonStack/scripts/engineering_preflight.py --quick
```
