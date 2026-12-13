// swift-tools-version: 6.0
// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import PackageDescription

let package = Package(
    name: "FocusLedger",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "FocusLedgerCore", targets: ["FocusLedgerCore"]),
        .library(name: "FocusLedger", targets: ["FocusLedger"]),
    ],
    dependencies: [
        .package(path: "../SymonKit"),
    ],
    targets: [
        .target(
            name: "FocusLedgerCore",
            dependencies: [
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/FocusLedgerCore"
        ),
        .target(
            name: "FocusLedger",
            dependencies: [
                "FocusLedgerCore",
                .product(name: "SymonKit", package: "SymonKit"),
            ],
            path: "Sources/FocusLedger",
            exclude: ["Resources"]
        ),
        .testTarget(
            name: "FocusLedgerCoreTests",
            dependencies: ["FocusLedgerCore"],
            path: "Tests/FocusLedgerCoreTests"
        ),
    ]
)
