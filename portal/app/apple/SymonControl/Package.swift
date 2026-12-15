// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "SymonControl",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "SymonControl", targets: ["SymonControl"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "SymonControl",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
                .product(name: "SymonInference", package: "SymonKit"),
            ],
            path: "Sources/SymonControl",
            exclude: ["Resources"]
        ),
    ]
)
