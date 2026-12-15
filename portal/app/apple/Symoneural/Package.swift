// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
//
// SyMoNeuRaL for iPhone 3.0: a native shell around https://symoneural.com, so the app is the
// same chat, Tools page and RavenCalc the website is, and every web deploy reaches it with no rebuild.

import PackageDescription

let package = Package(
    name: "Symoneural",
    platforms: [
        .iOS(.v17),
    ],
    products: [
        .library(name: "Symoneural", targets: ["Symoneural"]),
    ],
    targets: [
        .target(
            name: "Symoneural",
            path: "Sources/Symoneural",
            exclude: ["Resources"]
        ),
    ],
    swiftLanguageModes: [.v5]
)
