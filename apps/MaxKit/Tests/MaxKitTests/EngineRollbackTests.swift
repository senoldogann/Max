#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// Task 347, findings 1 and 5 of the owner's hardening pass: the Mac app put the previous engine
/// back before the database, kept going when the database restore failed, cleared the marker
/// anyway, and skipped the database entirely when there was no previous engine directory.
final class EngineRollbackTests: XCTestCase {
    private let first = Date(timeIntervalSince1970: 1_797_000_000)
    private let second = Date(timeIntervalSince1970: 1_797_000_600)

    func testDatabaseGoesBackBeforeThePreviousTreeAndTheMarkerLast() throws {
        let (layout, backup) = try failedUpdate(previousTree: true)

        let outcome = try EngineRollback(layout: layout).run(now: first)

        XCTAssertTrue(outcome.previousEngine)
        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertEqual(try liveVersion(layout), 15)
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.isPending)
        XCTAssertFalse(layout.hasInstallMarker)
        XCTAssertTrue(FileManager.default.fileExists(atPath: backup.path))
    }

    func testARollbackCutOffAfterTheDatabaseFinishesTheTreeAtRelaunch() throws {
        let (layout, backup) = try failedUpdate(previousTree: true)
        _ = try EngineDatabaseRestore(root: layout.root).restore(backup: backup, now: first)

        let relaunched = EngineInstallLayout(root: layout.root)
        XCTAssertTrue(resumePlan(relaunched).finishRollback)
        let outcome = try EngineRollback(layout: relaunched).run(now: second)

        XCTAssertNil(outcome.replacedDatabase, "a verified database is not restored twice")
        XCTAssertEqual(try liveVersion(layout), 15)
        XCTAssertEqual(relaunched.build, "1")
        XCTAssertFalse(relaunched.isPending)
        XCTAssertFalse(relaunched.hasInstallMarker)
    }

    func testARollbackCutOffBeforeTheMarkerWasClearedIsNotDiscardedAsStale() throws {
        let (layout, backup) = try failedUpdate(previousTree: true)
        _ = try EngineDatabaseRestore(root: layout.root).restore(backup: backup, now: first)
        XCTAssertTrue(try layout.rollback())

        let relaunched = EngineInstallLayout(root: layout.root)
        let plan = resumePlan(relaunched)
        XCTAssertTrue(plan.finishRollback)
        XCTAssertFalse(plan.discardMarker)
        _ = try EngineRollback(layout: relaunched).run(now: second)

        XCTAssertEqual(relaunched.build, "1")
        XCTAssertEqual(try liveVersion(layout), 15)
        XCTAssertFalse(relaunched.hasInstallMarker)
    }

    func testARestoreCutOffAfterTheLiveStoreMovedAsideRunsAgainFromTheBackup() throws {
        let (layout, _) = try failedUpdate(previousTree: true)
        let aside = layout.root.appendingPathComponent("database-replaced-interrupted")
        try FileManager.default.createDirectory(at: aside, withIntermediateDirectories: false)
        let live = EngineDatabaseSchema.store(in: layout.root)
        try FileManager.default.moveItem(at: live, to: aside.appendingPathComponent(live.lastPathComponent))

        _ = try EngineRollback(layout: EngineInstallLayout(root: layout.root)).run(now: first)

        XCTAssertEqual(try liveVersion(layout), 15)
        XCTAssertEqual(layout.build, "1")
        XCTAssertEqual(try EngineDatabaseSchema.read(database: aside.appendingPathComponent(live.lastPathComponent)), 16)
    }

    func testRepeatingAFinishedRollbackChangesNothing() throws {
        let (layout, _) = try failedUpdate(previousTree: true)
        _ = try EngineRollback(layout: layout).run(now: first)
        let before = try snapshot(layout.root)

        XCTAssertTrue(try layout.rollback())
        XCTAssertThrowsError(try EngineRollback(layout: layout).run(now: second)) {
            XCTAssertEqual($0 as? EngineRollbackError, .noRollback)
        }

        XCTAssertEqual(try snapshot(layout.root), before)
        XCTAssertEqual(layout.build, "1")
        XCTAssertEqual(try liveVersion(layout), 15)
    }

    func testARestoreThatDoesNotVerifyKeepsTheMarkerAndTheBackupAndTheFailedTree() throws {
        let (layout, backup) = try failedUpdate(previousTree: true)
        try sqlite(version: 14).write(to: backup)

        XCTAssertThrowsError(try EngineRollback(layout: layout).run(now: first)) {
            XCTAssertEqual($0 as? EngineRollbackError, .databaseNotRestored(expected: 15, found: 14))
        }

        XCTAssertEqual(layout.installMarker?.rollingBack, true)
        XCTAssertTrue(FileManager.default.fileExists(atPath: backup.path))
        XCTAssertTrue(layout.isPending, "the previous engine never meets an unverified database")
        XCTAssertTrue(resumePlan(EngineInstallLayout(root: layout.root)).finishRollback)
    }

    func testAMissingBackupIsAFailureThatLeavesEverythingInPlace() throws {
        let (layout, backup) = try failedUpdate(previousTree: true)
        try FileManager.default.removeItem(at: backup)

        XCTAssertThrowsError(try EngineRollback(layout: layout).run(now: first)) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupMissing)
        }

        XCTAssertEqual(try liveVersion(layout), 16)
        XCTAssertEqual(layout.installMarker?.rollingBack, true)
        XCTAssertTrue(layout.isPending)
    }

    func testAFailedFirstInstallOverASeededDatabaseStillRestoresIt() throws {
        let (layout, backup) = try failedUpdate(previousTree: false)
        XCTAssertEqual(backup.lastPathComponent, "maxd-previous.sqlite3")

        let outcome = try EngineRollback(layout: layout).run(now: first)

        XCTAssertFalse(outcome.previousEngine)
        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertEqual(try liveVersion(layout), 15)
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.engine.path))
        XCTAssertFalse(layout.hasInstallMarker)
        XCTAssertTrue(FileManager.default.fileExists(atPath: backup.path))
    }

    func testAnUnmigratedDatabaseIsLeftAlone() throws {
        let (layout, _) = try failedUpdate(previousTree: true)
        try sqlite(version: 15).write(to: EngineDatabaseSchema.store(in: layout.root))

        let outcome = try EngineRollback(layout: layout).run(now: first)

        XCTAssertNil(outcome.replacedDatabase)
        XCTAssertEqual(layout.build, "1")
    }

    /// A previous tree at build 1 (or none), a database at schema 15 backed up before the switch,
    /// the failed build 2 in place having migrated it to 16, and the rollback recorded.
    private func failedUpdate(previousTree: Bool) throws -> (EngineInstallLayout, URL) {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let layout = EngineInstallLayout(root: root)
        if previousTree {
            try layout.activate(stage(layout, build: "1"))
            try layout.finish()
        }
        try sqlite(version: 15).write(to: EngineDatabaseSchema.store(in: root))
        let backup = try XCTUnwrap(EngineDatabaseBackup(root: root).save(oldVersion: layout.build, now: first))
        let candidate = try stage(layout, build: "2")
        try layout.recordDatabaseBackup(backup, in: candidate)
        let marker = EngineInstallMarker(
            build: "2", databaseVersion: 15, databaseBackup: backup.lastPathComponent, rollingBack: false
        )
        try layout.writeInstallMarker(marker)
        try layout.activate(candidate)
        try sqlite(version: 16).write(to: EngineDatabaseSchema.store(in: root))
        try layout.writeInstallMarker(marker.beginningRollback(backup: layout.databaseBackupName))
        return (layout, backup)
    }

    private func stage(_ layout: EngineInstallLayout, build: String) throws -> URL {
        let source = layout.root.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: source, withIntermediateDirectories: false)
        try layout.prepare(source, build: build)
        return source
    }

    private func resumePlan(_ layout: EngineInstallLayout) -> EngineResumePlan {
        engineResumePlan(
            markerPresent: layout.hasInstallMarker, marker: layout.installMarker,
            installedBuild: layout.build, treePending: layout.isPending
        )
    }

    private func liveVersion(_ layout: EngineInstallLayout) throws -> Int? {
        try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: layout.root))
    }

    /// A SQLite header is all the schema reader needs from a store closed without its log.
    private func sqlite(version: UInt32) -> Data {
        var header = Array("SQLite format 3\u{0}".utf8) + Array(repeating: UInt8(0), count: 84)
        header[60] = UInt8(version >> 24 & 0xff)
        header[61] = UInt8(version >> 16 & 0xff)
        header[62] = UInt8(version >> 8 & 0xff)
        header[63] = UInt8(version & 0xff)
        return Data(header)
    }

    /// Every path under the data directory with its contents, to show a repeat changed nothing.
    private func snapshot(_ root: URL) throws -> [String: Data] {
        var files: [String: Data] = [:]
        let paths = try FileManager.default.subpathsOfDirectory(atPath: root.path)
        for path in paths {
            let url = root.appendingPathComponent(path)
            let isFile = try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true
            files[path] = try isFile ? Data(contentsOf: url) : Data()
        }
        return files
    }
}
#endif
