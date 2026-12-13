// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "SpecBench",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "SpecBenchCore", targets: ["SpecBenchCore"]),
        .library(name: "SpecBench", targets: ["SpecBench"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "SpecBenchCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/SpecBenchCore"
        ),
        .target(
            name: "SpecBench",
            dependencies: [
                "SpecBenchCore",
                .product(name: "SymonKit", package: "SymonKit"),
                .product(name: "SymonInference", package: "SymonKit"),
            ],
            path: "Sources/SpecBench",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "SpecBenchCoreTests",
            dependencies: ["SpecBenchCore"],
            path: "Tests/SpecBenchCoreTests"
        ),
    ]
)
