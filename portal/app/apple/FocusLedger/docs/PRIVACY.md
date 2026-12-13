# FocusLedger — Privacy & App Review Compliance

- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Zero telemetry, accounts, cloud sync, or third-party analytics)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **Encryption Declaration (`Info.plist`):** `ITSAppUsesNonExemptEncryption` is set to `false`.
- **App Review Compliance:** Zero login wall; 100% offline deterministic timer, rollup, and export engine (`Guideline 4.2` utility depth). Final public App Store release requires macOS `xcodebuild archive` (`PrivacyInfo.xcprivacy` validation + StoreKit 2 testing for the \$4.99 one-time purchase; `auto_publish: false`).
