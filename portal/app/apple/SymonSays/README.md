# SymonSays — the hub app (skeleton, not yet wired)

Migrated from the standalone `AppleApplications` project into the monorepo so the
work isn't orphaned outside git. **This is still the hello-world skeleton** — it
has not yet been brought to the standard the RavenCalc app sets in the sibling
directory.

Pending before this ships:

- Depend on `SymonKit` (currently zero dependencies, no networking).
- Add `Info.plist` (ATS local-networking + privacy keys), `PrivacyInfo.xcprivacy`,
  and a real `xtool.yml` with `bundleID: com.symonsays.hub` (currently the
  placeholder `com.example.symonsays`).
- Raise `swift-tools-version` to 6.0 and the deployment floor to iOS 17 / macOS 14,
  matching RavenCalc.
- Build the miner-first UI: the syminer control plane as the landing screen (via
  `SymonMiner` + the `SafetyEnvelope`), the app services and the cgminer bridge
  (`SymonCGMiner`) behind it, and the demo backend for App Review.

Until then it is not listed in any `distribution-*` manifest. RavenCalc is the
reference for how an app in this directory should look.
