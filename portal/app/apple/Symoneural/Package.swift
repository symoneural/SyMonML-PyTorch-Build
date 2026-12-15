// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "Symoneural",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "Symoneural", targets: ["Symoneural"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "Symoneural",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
                .product(name: "SymonInference", package: "SymonKit"),
            ],
            path: "Sources/Symoneural",
            exclude: ["Resources"]
        ),
    ]
)
