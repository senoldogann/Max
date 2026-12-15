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
        .library(name: "MaxKit", targets: ["MaxKit"]),
        // The share extensions link only this (task 444): the inbox and
        // the sheet, without the rest of MaxKit in the extension.
        .library(name: "MaxKitShare", targets: ["MaxKitShare"])
    ],
    targets: [
        .target(
            name: "MaxKit",
            // The drain reads the extensions' inbox (task 444).
            dependencies: ["MaxKitShare"],
            resources: [.process("Resources")]
        ),
        .target(
            name: "MaxKitShare",
            resources: [.process("Resources")]
        ),
        .testTarget(
            name: "MaxKitTests",
            dependencies: ["MaxKit", "MaxKitShare"],
            // Read from disk by path: the engine's pytest parses the
            // same fixture file, so it is not a bundle resource.
            exclude: ["Fixtures"]
        ),
        .testTarget(
            name: "MaxKitShareTests",
            dependencies: ["MaxKitShare"]
        )
    ],
    swiftLanguageModes: [.v6]
)
