# `portal/app/apple` — First-Party Apple & Swift Workspace

Copyright © SymonSaysLLC. Proprietary Software (100% first-party provenance).

This directory hosts Garrett's native Swift / SwiftUI packages integrated into `SymonStack`:

| Package | Kind | Role |
|---|---|---|
| [`SymonKit`](SymonKit/) | Swift 6.0 Library (`SymonKit`, `SymonInference`) | Shared HTTP/SSE SDK talking to SymonStack `:9100` / `https://symoneural.com` (`/v1/chat/completions`, `/v1/models`, `/api/ravencalc/compute`, `/api/sigils/state`, `/api/streamer/health`, `/api/apps`) |
| [`Symoneural`](Symoneural/) | iOS 17 SwiftUI App (`xtool`) | SyMoNeuRaL 3.0: native shell around https://symoneural.com (WKWebView; persistent sign-in, Safari sheet for outside links, share-sheet downloads, offline retry). Same UI as the web app; web deploys reach it without a rebuild |
| [`RavenCalc`](RavenCalc/) | iOS 17 / macOS 14 SwiftUI App (`xtool`) | Symbolic calculus & exact math client backed by `/api/ravencalc/compute` |
| [`SymonSays`](SymonSays/) | iOS 17 / macOS 14 Hub App | Unified SymonStack hub & service monitor (`SymonKit` connected) |
| [`SymoNeuralTVRestream`](SymoNeuralTVRestream/) | Swift 6.2 Hummingbird 2.0 Server | Companion HTTP/ffmpeg HLS restreamer (`engine/app/streamer` upstream companion) |

## Host & Linux `xtool` Build Rules

1. **Zero Apple SDK or Build Artifacts in Git:** Never vendor Xcode `.xip`, `darwin.artifactbundle`, `.build/`, `.xtool-tmp/`, or signing identities inside `portal/app/apple/`.
2. **Test on Linux:**
   ```bash
   swift test --package-path portal/app/apple/SymonKit
   ```
3. **Device Builds on Linux (`xtool`):** Each iOS/macOS app ships `Package.swift`, `xtool.yml`, and `Info.plist` for on-host IPA/app packaging using Garrett's local `swift` (`~/.local/share/swiftly/bin/swift`) and `xtool` (`~/.local/bin/xtool`) toolchain.
