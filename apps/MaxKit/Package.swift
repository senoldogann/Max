// swift-tools-version: 6.2
import PackageDescription

// MaxKitCore holds the wire models, decoding and pure state logic: Foundation
// only, so it builds and tests on Linux. MaxKit keeps the SwiftUI, AppKit,
// UIKit and Apple-only framework code and re-exports MaxKitCore. Off Apple
// platforms only Foundation-only targets and their tests exist (task 651).
var targets: [Target] = [
    .target(name: "MaxKitCore"),
    .testTarget(
        name: "MaxKitCoreTests",
        dependencies: ["MaxKitCore"]
    ),
    // Task 312: a parser with no product or app dependency until native review.
    .target(name: "VaultCSVShape"),
    .testTarget(name: "VaultCSVShapeTests", dependencies: ["VaultCSVShape"])
]
var products: [Product] = []

#if canImport(Darwin)
targets += [
    .target(
        name: "MaxKit",
        // The drain reads the extensions' inbox (task 444).
        dependencies: ["MaxKitCore", "MaxKitShare"],
        resources: [.process("Resources")]
    ),
    .testTarget(
        name: "MaxKitTests",
        dependencies: ["MaxKit", "MaxKitShare"],
        // Read from disk by path: the engine's pytest parses the
        // same fixture file, so it is not a bundle resource.
        exclude: ["Fixtures"]
    ),
    // The share extensions link only MaxKitShare (task 444): the inbox and
    // the sheet, without the rest of MaxKit in the extension.
    .target(
        name: "MaxKitShare",
        resources: [.process("Resources")]
    ),
    .testTarget(
        name: "MaxKitShareTests",
        dependencies: ["MaxKitShare"]
    )
]
products += [
    .library(name: "MaxKit", targets: ["MaxKit"]),
    .library(name: "MaxKitShare", targets: ["MaxKitShare"]),
    // The widget extensions link only MaxKitCore (task 456): the
    // snapshot model and store, without the rest of MaxKit.
    .library(name: "MaxKitCore", targets: ["MaxKitCore"])
]
#endif

let package = Package(
    name: "MaxKit",
    defaultLocalization: "en",
    platforms: [
        .iOS("26.0"),
        .macOS("26.0")
    ],
    products: products,
    targets: targets,
    swiftLanguageModes: [.v6]
)
