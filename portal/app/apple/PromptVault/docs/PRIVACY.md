# PromptVault — Privacy & App Review Compliance

- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Zero telemetry, accounts, crash trackers, or third-party analytics)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **Strict-Local Air-Gap Default:** PromptVault starts in Strict-Local mode with all network evaluation disabled. Prompts, variables, diffs, and token/cost matrices stay 100% on-device. Optional Symon 27B evaluation only executes when the user disables Strict-Local mode and explicitly triggers an evaluation call to their configured SymonStack host.
- **App Review Compliance:** Zero login wall; full parameterized vault, leak scanner, token/cost matrix, and diff workbench operate completely offline (`Guideline 4.2`). Final public App Store release requires macOS `xcodebuild archive` (`PrivacyInfo.xcprivacy` validation + StoreKit 2 IAP testing for Pro Unlock; `auto_publish: false`).
