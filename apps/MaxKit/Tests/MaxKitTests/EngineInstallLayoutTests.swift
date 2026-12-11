#if os(macOS)
import Darwin
import Foundation
import XCTest
@testable import MaxKit

final class EngineInstallLayoutTests: XCTestCase {
    func testFreshInstallAndUpdateKeepsPreviousTreeUntilVerified() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, version: "1"))
        XCTAssertTrue(layout.isPending)
        XCTAssertEqual(layout.version, "1")
        try layout.finish()

        try layout.activate(stage(layout, version: "2"))
        XCTAssertEqual(layout.version, "2")
        XCTAssertTrue(layout.isPending)
        XCTAssertTrue(FileManager.default.fileExists(atPath: layout.backup.path))
        try layout.finish()
        XCTAssertFalse(layout.isPending)
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.backup.path))
    }

    func testRelaunchCanRollBackAnUnverifiedUpdate() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, version: "1"))
        try layout.finish()
        try layout.activate(stage(layout, version: "2"))
        let relaunched = EngineInstallLayout(root: layout.root)

        XCTAssertTrue(relaunched.isPending)
        XCTAssertTrue(try relaunched.rollback())
        XCTAssertFalse(relaunched.isPending)
        XCTAssertEqual(relaunched.version, "1")
    }

    func testCrashBetweenExchangeAndMovingBackupRecoversPreviousVersion() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, version: "1"))
        try layout.finish()
        try FileManager.default.moveItem(at: stage(layout, version: "2"), to: layout.candidate)
        XCTAssertEqual(
            renameatx_np(AT_FDCWD, layout.candidate.path, AT_FDCWD, layout.engine.path, UInt32(RENAME_SWAP)),
            0
        )

        let relaunched = EngineInstallLayout(root: layout.root)
        XCTAssertTrue(relaunched.isPending)
        XCTAssertTrue(try relaunched.rollback())
        XCTAssertFalse(relaunched.isPending)
        XCTAssertEqual(relaunched.version, "1")
    }

    func testUnverifiedFirstInstallIsRemovedOnRollback() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, version: "1"))

        XCTAssertFalse(try layout.rollback())
        XCTAssertFalse(layout.isPending)
        XCTAssertNil(layout.version)
    }

    func testDanglingDevelopmentSymlinkIsNeverReplaced() throws {
        let layout = try makeLayout()
        let target = layout.root.appendingPathComponent("missing-checkout")
        try FileManager.default.createSymbolicLink(at: layout.engine, withDestinationURL: target)

        XCTAssertTrue(layout.isDevelopment)
        let staged = try stage(layout, version: "1")
        XCTAssertThrowsError(try layout.activate(staged))
        XCTAssertEqual(
            try FileManager.default.destinationOfSymbolicLink(atPath: layout.engine.path),
            target.path
        )
    }

    func testPendingInstallKeepsBackupPathAcrossAppRestart() throws {
        let layout = try makeLayout()
        let candidate = try stage(layout, version: "2")
        let backup = layout.root.appendingPathComponent("backups/maxd-1.sqlite3")
        try layout.recordDatabaseBackup(backup, in: candidate)
        try layout.activate(candidate)

        XCTAssertEqual(EngineInstallLayout(root: layout.root).databaseBackup, backup)
    }

    func testFailedVersionSurvivesRelaunchAndCanBeClearedForExplicitRetry() throws {
        let layout = try makeLayout()
        try layout.recordFailedVersion("2")
        let reopened = EngineInstallLayout(root: layout.root)
        XCTAssertEqual(reopened.failedVersion, "2")

        try reopened.clearFailedVersion()
        XCTAssertNil(layout.failedVersion)
    }

    private func makeLayout() throws -> EngineInstallLayout {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return EngineInstallLayout(root: root)
    }

    private func stage(_ layout: EngineInstallLayout, version: String) throws -> URL {
        let source = layout.root.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: source, withIntermediateDirectories: false)
        try layout.prepare(source, version: version)
        return source
    }
}
#endif
