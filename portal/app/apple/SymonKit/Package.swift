// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "SymonKit",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "SymonKit", targets: ["SymonKit"]),
        .library(name: "SymonInference", targets: ["SymonInference"]),
    ],
    targets: [
        .target(
            name: "SymonKit",
            path: "Sources/SymonKit"
        ),
        .target(
            name: "SymonInference",
            dependencies: ["SymonKit"],
            path: "Sources/SymonInference"
        ),
        .testTarget(
            name: "SymonKitTests",
            dependencies: ["SymonKit", "SymonInference"],
            path: "Tests/SymonKitTests"
        ),
    ]
)
