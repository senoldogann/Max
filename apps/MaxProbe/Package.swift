// swift-tools-version: 6.2
import PackageDescription

// A headless probe that runs one scripted session against a real
// engine through MaxKit's public API. It is its own package, never a
// target of MaxKit's Package.swift, so the same sources build against
// the baseline tag's MaxKit (copied into a worktree at the tag, where
// the path dependency below resolves to that worktree's MaxKit) and
// against this checkout's. Only public API that exists at the
// baseline tag may be used here, or the baseline build breaks.
let package = Package(
    name: "MaxProbe",
    platforms: [
        .macOS("26.0")
    ],
    dependencies: [
        .package(path: "../MaxKit")
    ],
    targets: [
        .executableTarget(
            name: "MaxProbe",
            dependencies: [
                .product(name: "MaxKit", package: "MaxKit")
            ]
        )
    ],
    swiftLanguageModes: [.v6]
)
