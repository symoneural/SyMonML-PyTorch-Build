---
name: browser-and-mobile-qa
description: >-
  Execute multi-viewport desktop/tablet/mobile Playwright QA, accessibility checks, and mobile IPA/APK device checks.
license: SymonSaysLLC Proprietary License 1.0
---

# browser-and-mobile-qa

## Permissions Required
- **Classification:** Class B (QA account / staging only)

## Verified SymonStack References
- `tests/test_commercial_quality_audit.py`
- `tests/test_graphite_browser_checks.py`
- `scripts/install_ios_portfolio.sh`

## Procedure
1. Inspect real rendered desktop (`1280px+`), tablet (`768px`), and mobile (`390px`) layouts including console & network errors.
2. On Apple/Android hardware, verify bundle IDs, versions, settings persistence (`SymonControl`), and real auth/chat flows.
3. Keep synthetic tests isolated cleanly from genuine live revenue orders.

## Verification Step
```bash
PYTHONPATH=/home/google/SymonStack /home/google/SymonStack/.venv/bin/python -m unittest discover -s /home/google/SymonStack/tests -p test_commercial_quality_audit.py -v
```
