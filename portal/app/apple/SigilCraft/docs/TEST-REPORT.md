# SigilCraft — Automated Build & Test Report (`v1.0-b1`)

- **App Identifier:** `com.symonsays.sigilcraft` (`SigilCraft`)
- **Automated Unit Tests (`swift test --filter SigilCraftCoreTests`):**
  - Executed: `4` tests, `0` failures (`0.012s`)
  - Covered: SVG generation & XML-safe title escaping, border-connected chroma-key cutout with enclosed interior hole preservation, die-cut vinyl border expansion, and atomic `FileManager` Vault persistence round-trip/favorite/delete.
- **Native iOS Release Build (`/usr/local/bin/xtool dev build --configuration release --sign --ipa`):**
  - Target: `arm64-apple-ios` (iOS 17+ / iPhone 16 Pro & iPadOS 17+)
  - Compilation time: `18.13s`
  - Signed IPA: `/home/google/SymonBuilds/signed/SigilCraft.ipa` (`~2.7 MiB`, embedded provisioning, valid `_CodeSignature/CodeResources`, arm64 Mach-O `cffaedfe`).
- **Remaining Gap Marked Explicitly:** Root `PrivacyInfo.xcprivacy` exists in source (`PrivacyInfo.xcprivacy`), while Linux `xtool` bundles `Info.plist`, binary, provisioning, and icon. Final App Store Connect submission still requires macOS `xcodebuild archive` (`Assets.xcassets` + bundled `PrivacyInfo.xcprivacy` check) and StoreKit 2 Pro testing (`auto_publish: false`).
