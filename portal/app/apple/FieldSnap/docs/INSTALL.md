# FieldSnap — Installation & Licensing

- **Provenance & License:** 100% First-Party Proprietary Software (`Copyright © SymonSaysLLC`). Uses standard Apple iOS frameworks + internal `SymonKit` (`../SymonKit`). Zero copyleft (GPL/AGPL) dependencies.
- **Automated Linux Core Test Command:**
  ```bash
  PATH=/home/google/.local/share/swiftly/toolchains/6.4.0/usr/bin:/usr/local/bin:/usr/bin:/bin \
    swift test --package-path /home/google/SymonStack/.worktrees/app-factory/portal/app/apple/FieldSnap
  ```
- **Automated Linux Cross-Build & Sign Command (xtool + Darwin SDK):**
  - Signed Release `.ipa`: `/usr/local/bin/xtool dev build --configuration release --sign --ipa`
  - Bundle ID: `com.symonsays.fieldsnap`
- **iPhone / iPad Install (After USB Connect + Unlock):**
  ```bash
  bash /home/google/SymonStack/scripts/install_ios_portfolio.sh
  ```
