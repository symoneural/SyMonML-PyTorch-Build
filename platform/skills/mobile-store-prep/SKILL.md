---
name: mobile-store-prep
description: >-
  Prepare compliant iOS App Store / TestFlight and Google Play Internal/Closed track packages without auto-publishing.
license: SymonSaysLLC Proprietary License 1.0
---

# mobile-store-prep

## Permissions Required
- **Classification:** Class D (explicit founder release approval mandatory)

## Verified SymonStack References
- `docs/MOBILE-DISTRIBUTION-ROADMAP.md`
- `platform/mobile/`

## Procedure
1. Verify `PrivacyInfo.xcprivacy`, account deletion flow compliance, non-empty usage descriptions, and StoreKit/Play Billing alignment.
2. Hand off Linux-verified Swift packages cleanly to authorized macOS Xcode runners for `.xcarchive` -> TestFlight submission.
3. Stage release candidates internally ONLY; pause cleanly for Garrett & Ben sign-off before external submission.

## Verification Step
```bash
bash /home/google/SymonStack/scripts/install_ios_portfolio.sh --check
```
