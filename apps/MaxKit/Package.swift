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
            dependencies: ["MaxKit"]
        )
    ],
    swiftLanguageModes: [.v6]
)
