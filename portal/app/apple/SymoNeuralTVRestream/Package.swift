// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "SymoNeuralTVRestream",
    platforms: [
        .macOS(.v13)
    ],
    products: [
        .executable(name: "symoneural-tv-restream", targets: ["SymoNeuralTVRestream"])
    ],
    dependencies: [
        .package(url: "https://github.com/hummingbird-project/hummingbird.git", from: "2.0.0")
    ],
    targets: [
        .executableTarget(
            name: "SymoNeuralTVRestream",
            dependencies: [
                .product(name: "Hummingbird", package: "hummingbird"),
                .product(name: "HummingbirdFoundation", package: "hummingbird")
            ],
            path: "Sources/SymoNeuralTVRestream"
        )
    ]
)
