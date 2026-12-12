// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "symon-swift",
    platforms: [.macOS(.v14)],
    dependencies: [
        .package(path: "../../../portal/app/apple/SymonKit"),
    ],
    targets: [
        .executableTarget(
            name: "symon-swift",
            dependencies: ["SymonKit"],
            path: "Sources/symon-swift"
        ),
    ]
)
