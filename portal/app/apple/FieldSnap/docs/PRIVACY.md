# FieldSnap — Privacy & App Review Compliance

- **Zero-Cloud Architecture:** FieldSnap performs all EXIF metadata inspection, binary GPS/XMP/IPTC scrubbing, batch aspect cropping, and expense CSV vault storage 100% on-device. No photos, coordinates, receipts, or expense logs are ever transmitted over the network.
- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Zero data collected)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **Permissions (`Info.plist`):**
  - `ITSAppUsesNonExemptEncryption`: `false`
  - `NSPhotoLibraryUsageDescription`: Used strictly when the user chooses to pick photos via `PhotosPicker` for EXIF inspection, scrubbing, or batch cropping.
  - `NSPhotoLibraryAddUsageDescription`: Used strictly when the user explicitly taps Save to write scrubbed or cropped images back to their Photo Library.
- **App Review Compliance Status:**
  - Includes a built-in synthetic GPS-tagged sample JPEG so App Review can test EXIF GPS inspection, privacy risk detection, and one-tap scrubbing immediately without granting photo library permissions.
  - Zero third-party analytics SDKs, zero tracking domains, zero external checkout links (`Guideline 3.1.1`).
  - **macOS / Xcode Dependency Before Public App Store Submission:** Requires macOS `xcodebuild` archive, `.car` asset catalog compilation, StoreKit 2 verification if adding optional add-ons, and human founder release approval (`auto_publish: false`).
