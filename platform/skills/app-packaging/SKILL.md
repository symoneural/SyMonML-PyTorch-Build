---
name: app-packaging
description: >-
  Package versioned IPAs, APKs, web dist bundles, `.deb` packages, checksums, and SymonCloud-verified artifacts.
license: SymonSaysLLC Proprietary License 1.0
---

# app-packaging

## Permissions Required
- **Classification:** Class A/B (local build + SymonCloud push)

## Verified SymonStack References
- `scripts/install_ios_portfolio.sh`
- `scripts/symoncloud_storage.sh`
- `portal/app/android/SymonTV`

## Procedure
1. Build in Release configuration (`xtool dev build --configuration release --sign --ipa`, Gradle `assembleRelease`, Vite `build`).
2. Verify binary architecture (`cffaedfe` arm64 / APK signatures), icons, privacy manifests, and SHA-256 digests.
3. Push completed artifacts via `scripts/symoncloud_storage.sh push` and verify with `restore-test` before cleaning scratch caches.

## Verification Step
```bash
bash /home/google/SymonStack/scripts/symoncloud_storage.sh verify
```
