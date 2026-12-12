---
name: native-mobile-dev
description: >-
  Develop and maintain native iOS (Swift 6.4 / xtool) and Android/TV (Kotlin / Jetpack Compose / Gradle) clients.
license: SymonSaysLLC Proprietary License 1.0
---

# native-mobile-dev

## Permissions Required
- **Classification:** Class A (Swift/xtool & Android SDK)

## Verified SymonStack References
- `.worktrees/dev-apps/portal/app/apple/SymonKit`
- `portal/app/android/SymonTV`
- `scripts/install_ios_portfolio.sh`

## Procedure
1. Share networking, streaming SSE, auth, and model descriptors cleanly through `SymonKit` and `SymonInference`.
2. Ensure iOS payloads match FastAPI schema (`studio_mode`, `reasoning`, `privacy_mode`, `open_mcp_enabled`) and run `swift test`.
3. Keep build intermediates in `/home/google/SymonBuilds/` and never alter `/home/google/SymonBuilds/SymonControl.ipa` baseline.

## Verification Step
```bash
PATH="/home/google/.local/share/swiftly/toolchains/6.4.0/usr/bin:$PATH" swift test --package-path /home/google/SymonStack/.worktrees/dev-apps/portal/app/apple/SymonKit --scratch-path /home/google/SymonBuilds/symonkit-test-build
```
