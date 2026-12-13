# SigilCraft — Privacy & App Review Compliance

- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Empty for offline core functionality)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **Permissions (`Info.plist`):**
  - `PHPickerViewController` provides out-of-process photo picking (`NSPhotoLibraryUsageDescription` + `NSPhotoLibraryAddUsageDescription` for optional PNG save).
  - `NSLocalNetworkUsageDescription` + `NSAllowsLocalNetworking = true` ONLY when customer explicitly supplies a local SymonStack compute host.
- **App Review Compliance Status:**
  - `Offline Studio & Matte`: Ready (contains built-in sample calibration sprite so Apple Reviewers can test cutout without photo permission grants).
  - **macOS / Xcode Dependency Before Public App Store Submission:** Requires macOS `xcodebuild` archive, `.car` asset catalog polish, StoreKit 2 Pro unlock product testing if gating Pro exports, and human founder release approval (`auto_publish: false`).
