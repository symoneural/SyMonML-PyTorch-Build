// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "LocalPulse",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "LocalPulseCore", targets: ["LocalPulseCore"]),
        .library(name: "LocalPulse", targets: ["LocalPulse"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "LocalPulseCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/LocalPulseCore"
        ),
        .target(
            name: "LocalPulse",
            dependencies: [
                "LocalPulseCore",
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/LocalPulse",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "LocalPulseCoreTests",
            dependencies: ["LocalPulseCore"],
            path: "Tests/LocalPulseCoreTests"
        ),
    ]
)
