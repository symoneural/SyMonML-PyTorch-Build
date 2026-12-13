// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "FieldSnap",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "FieldSnapCore", targets: ["FieldSnapCore"]),
        .library(name: "FieldSnap", targets: ["FieldSnap"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "FieldSnapCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/FieldSnapCore"
        ),
        .target(
            name: "FieldSnap",
            dependencies: [
                "FieldSnapCore",
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/FieldSnap",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "FieldSnapCoreTests",
            dependencies: ["FieldSnapCore"],
            path: "Tests/FieldSnapCoreTests"
        ),
    ]
)
