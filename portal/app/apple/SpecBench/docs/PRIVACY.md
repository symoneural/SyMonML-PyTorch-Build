# SpecBench — Privacy & App Review Compliance

- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Zero telemetry, accounts, or analytics in core offline mode)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **App Review Compliance:** Zero login wall; 100% deterministic math runs offline (`Guideline 4.2` utility depth). Final public App Store release requires macOS `xcodebuild archive` (`PrivacyInfo.xcprivacy` binary validation + StoreKit 2 IAP testing if gating Pro exports; `auto_publish: false`).
