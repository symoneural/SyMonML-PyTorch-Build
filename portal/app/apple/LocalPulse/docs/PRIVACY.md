# LocalPulse — Privacy & App Review Compliance

- **Privacy Manifest (`PrivacyInfo.xcprivacy`):**
  - `NSPrivacyTracking`: `false`
  - `NSPrivacyCollectedDataTypes`: `[]` (Zero third-party telemetry, accounts, or cloud relays; probes run directly from the user's device to endpoints they configure)
  - `NSPrivacyAccessedAPITypes`: `NSPrivacyAccessedAPICategoryUserDefaults` (`CA92.1`), `NSPrivacyAccessedAPICategoryFileTimestamp` (`C617.1`)
- **Local Network Permission:** Declares `NSLocalNetworkUsageDescription` and `NSAllowsLocalNetworking` so iOS/iPadOS users can explicitly probe private LAN/RFC1918/mDNS endpoints and local GPU servers.
- **App Review Compliance:** Zero login wall; endpoint watchlist, TLS expiry analyzer, and JSON snapshot diffing operate fully on-device (`Guideline 4.2` utility depth). Final public App Store release requires macOS `xcodebuild archive` (`PrivacyInfo.xcprivacy` binary validation + StoreKit 2 IAP testing for the \$6.99 One-Time Pro Unlock; `auto_publish: false`).
