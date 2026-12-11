#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

final class EngineBuildTests: XCTestCase {
    private let build = String(repeating: "0123456789abcdef", count: 4)

    func testSettledTreeWithTheBundledBuildIsCurrent() {
        XCTAssertEqual(
            engineInstallDecision(installed: build, bundled: build, pending: false, hasExecutable: true),
            .current
        )
    }

    func testChangedBuildMissingTreePendingTreeOrMissingExecutableInstalls() {
        let other = String(repeating: "f", count: 64)
        let cases: [(String?, Bool, Bool)] = [
            (other, false, true),
            (nil, false, true),
            (build, true, true),
            (build, false, false),
        ]
        for (installed, pending, hasExecutable) in cases {
            XCTAssertEqual(
                engineInstallDecision(
                    installed: installed, bundled: build, pending: pending, hasExecutable: hasExecutable
                ),
                .install
            )
        }
    }

    func testTreeInstalledBeforeBuildIdsUpdatesOnce() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let layout = EngineInstallLayout(root: root)
        try FileManager.default.createDirectory(at: layout.engine, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        try "0.1.0".write(to: layout.engine.appendingPathComponent(".max-version"), atomically: true, encoding: .utf8)

        XCTAssertEqual(layout.build, "0.1.0")
        XCTAssertEqual(
            engineInstallDecision(installed: layout.build, bundled: build, pending: false, hasExecutable: true),
            .install
        )
    }

    func testReportMatchesTheBuildOrALegacyVersionReceipt() {
        XCTAssertTrue(engineReportMatches(expected: build, engineVersion: "0.1.0", engineBuild: build))
        XCTAssertFalse(engineReportMatches(expected: build, engineVersion: "0.1.0", engineBuild: "other"))
        // An old engine still running reports no build and must not pass for the new one.
        XCTAssertFalse(engineReportMatches(expected: build, engineVersion: "0.1.0", engineBuild: nil))
        // A restored tree from before build ids: its receipt and report hold the marketing version.
        XCTAssertTrue(engineReportMatches(expected: "0.1.0", engineVersion: "0.1.0", engineBuild: nil))
        XCTAssertFalse(engineReportMatches(expected: "0.1.0", engineVersion: "0.1.0", engineBuild: build))
    }

    func testBundledBuildIsReadTrimmedAndAnEmptyFileThrows() throws {
        let engine = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let file = engine.appendingPathComponent(EngineBuild.relativePath)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: engine) }

        XCTAssertThrowsError(try EngineBuild.read(engine: engine))
        try (build + "\n").write(to: file, atomically: true, encoding: .utf8)
        XCTAssertEqual(try EngineBuild.read(engine: engine), build)
        try "\n".write(to: file, atomically: true, encoding: .utf8)
        XCTAssertThrowsError(try EngineBuild.read(engine: engine))
    }
}
#endif
