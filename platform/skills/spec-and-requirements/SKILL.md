---
name: spec-and-requirements
description: >-
  Convert product ideas into scoped technical specifications, commercial assessments, and non-goals before coding.
license: SymonSaysLLC Proprietary License 1.0
---

# spec-and-requirements

## Permissions Required
- **Classification:** Class B (read-only repo/docs)

## Verified SymonStack References
- `docs/EXECUTIVE-DASHBOARD.md`
- `docs/COMMERCIAL-ARCHITECTURE-AND-PRICING-REPORT.md`

## Procedure
1. Search `docs/EXECUTIVE-DASHBOARD.md` and `platform/factory/component-registry.json` to ensure no duplicate product exists.
2. Define user problem, target platform archetype (`platform/factory/archetypes.json`), monetization vs token billing fit, and license boundary.
3. Record concrete acceptance criteria, failure modes, and security/PII boundaries before assigning engineering agents.

## Verification Step
```bash
grep -E '^#|^##|BRQ-' docs/EXECUTIVE-DASHBOARD.md
```
