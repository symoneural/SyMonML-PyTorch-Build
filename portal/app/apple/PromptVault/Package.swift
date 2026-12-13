// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "PromptVault",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "PromptVaultCore", targets: ["PromptVaultCore"]),
        .library(name: "PromptVault", targets: ["PromptVault"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "PromptVaultCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/PromptVaultCore"
        ),
        .target(
            name: "PromptVault",
            dependencies: [
                "PromptVaultCore",
                .product(name: "SymonKit", package: "SymonKit"),
                .product(name: "SymonInference", package: "SymonKit"),
            ],
            path: "Sources/PromptVault",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "PromptVaultCoreTests",
            dependencies: ["PromptVaultCore"],
            path: "Tests/PromptVaultCoreTests"
        ),
    ]
)
