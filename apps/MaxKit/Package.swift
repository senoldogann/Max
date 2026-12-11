// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "MaxKit",
    defaultLocalization: "en",
    platforms: [
        .iOS("26.0"),
        .macOS("26.0")
    ],
    products: [
        .library(name: "MaxKit", targets: ["MaxKit"])
    ],
    targets: [
        .target(
            name: "MaxKit",
            resources: [.process("Resources")]
        ),
        .testTarget(
            name: "MaxKitTests",
            dependencies: ["MaxKit"],
            // Read from disk by path: the engine's pytest parses the
            // same fixture file, so it is not a bundle resource.
            exclude: ["Fixtures"]
        )
    ],
    swiftLanguageModes: [.v6]
)
