# SigilCraft — Installation & Licensing

- **Provenance & License:** 100% First-Party Proprietary Software (`Copyright © SymonSaysLLC`). Uses standard Apple iOS frameworks + internal `SymonKit` (`Sources/SymonKit`). Zero copyleft (GPL/AGPL) dependencies.
- **Automated Linux Cross-Build & Sign Command (xtool + Darwin SDK):**
  - Core tests: `swift test` in `portal/app/apple/SigilCraft` (with Swift 6.4 toolchain on PATH).
  - Signed Release `.ipa`: `/usr/local/bin/xtool dev build --configuration release --sign --ipa` (via `scripts/install_ios_portfolio.sh`).
- **One-Command iPhone 16 Pro Install (After USB Connect + Unlock):**
  ```bash
  bash /home/google/SymonStack/scripts/install_ios_portfolio.sh
  ```
