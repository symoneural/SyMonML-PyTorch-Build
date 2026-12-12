# SpecBench — Automated Build & Test Report (`v1.0-b1`)

- **App Identifier:** `com.symonsays.specbench` (`SpecBench`)
- **Automated Unit Tests (`swift test --filter SpecBenchCoreTests`):**
  - Executed: `4` tests, `0` failures (`0.103s`)
  - Covered: Linear & affine unit conversions (`Length`, `Temperature`), Ohm/DC power solvers + division/input guards, RF dBm/Watts/FSPL math, Mechanical Worst-Case + RSS tolerance stackup, Thermal junction/CFM budgets, 32-bit hex/binary bitfield inspection, and atomic Notebook JSON/CSV/Markdown persistence.
- **Native iOS Release Build (`/usr/local/bin/xtool dev build --configuration release --sign --ipa`):**
  - Compilation time: `16.47s`
  - Signed IPA: `/home/google/SymonBuilds/signed/SpecBench.ipa` (`~1.4 MiB`, valid `_CodeSignature/CodeResources`, `embedded.mobileprovision`, Mach-O `cffaedfe`).
- **Remaining Gap Marked Explicitly:** Root `PrivacyInfo.xcprivacy` is authored in source; final App Store Connect submission requires macOS `xcodebuild archive` and StoreKit 2 Pro testing (`auto_publish: false`).
