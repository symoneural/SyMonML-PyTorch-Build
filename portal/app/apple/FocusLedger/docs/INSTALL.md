# FocusLedger — Installation & Licensing

- **Provenance & License:** 100% First-Party Proprietary Software (`Copyright © SymonSaysLLC`). Uses standard Apple frameworks + internal `SymonKit`. Zero copyleft dependencies.
- **Linux Unit Test Verification:**
  ```bash
  PATH=/home/google/.local/share/swiftly/toolchains/6.4.0/usr/bin:/usr/local/bin:/usr/bin:/bin \
    swift test --package-path /home/google/SymonStack/.worktrees/app-factory/portal/app/apple/FocusLedger
  ```
- **iOS/iPadOS Build & Install:**
  ```bash
  bash /home/google/SymonStack/scripts/install_ios_portfolio.sh
  ```
