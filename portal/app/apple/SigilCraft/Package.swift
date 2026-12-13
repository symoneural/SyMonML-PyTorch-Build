// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "SigilCraft",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "SigilCraftCore", targets: ["SigilCraftCore"]),
        .library(name: "SigilCraft", targets: ["SigilCraft"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "SigilCraftCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/SigilCraftCore"
        ),
        .target(
            name: "SigilCraft",
            dependencies: [
                "SigilCraftCore",
                .product(name: "SymonKit", package: "SymonKit"),
                .product(name: "SymonInference", package: "SymonKit"),
            ],
            path: "Sources/SigilCraft",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "SigilCraftCoreTests",
            dependencies: ["SigilCraftCore"],
            path: "Tests/SigilCraftCoreTests"
        ),
    ]
)
