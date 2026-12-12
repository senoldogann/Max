#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// Task 347, findings 1 and 5 of the owner's hardening pass: the Mac app kept going when the
/// database restore failed, cleared the marker anyway, and skipped the database entirely when
/// there was no previous engine directory. The failed tree leaves the start path first, then the
/// database goes back and is verified, then the previous tree comes back, and the marker goes last.
final class EngineRollbackTests: XCTestCase {
    private let first = Date(timeIntervalSince1970: 1_797_000_000)
    private let second = Date(timeIntervalSince1970: 1_797_000_600)

    func testThePreviousTreeThenTheDatabaseGoBackAndTheMarkerLast() throws {
        let fixture = try failedUpdate(previousTree: true)

        let outcome = try fixture.rollBack(at: first)

        XCTAssertTrue(outcome.previousEngine)
        XCTAssertEqual(outcome.replacedDatabase?.lastPathComponent, try fixture.replacedFolders().first)
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.isPending)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
        XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.backup.path))
    }

    /// Review finding 1: the tree step runs first. A pass cut off after it (here by a missing
    /// backup) leaves the previous tree and a marker that still holds the database restore.
    func testAPassCutOffAfterTheTreeStepLeavesThePreviousTreeAndTheDatabasePending() throws {
        let fixture = try failedUpdate(previousTree: true)
        let aside = fixture.root.appendingPathComponent("held")
        try FileManager.default.moveItem(at: fixture.backup, to: aside)

        XCTAssertThrowsError(try fixture.rollBack(at: first)) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupMissing)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.engine.path), "MaxAgent has nothing to start")
        XCTAssertEqual(try fixture.marker()?.rollingBack, true)
        XCTAssertEqual(try fixture.marker()?.databaseRestored, false)
        XCTAssertEqual(try fixture.liveVersion(), 16)
        XCTAssertTrue(try fixture.resumePlan().finishRollback)

        try FileManager.default.moveItem(at: aside, to: fixture.backup)
        let outcome = try fixture.rollBack(at: second)

        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    func testAFailedFirstInstallCutOffAfterItsTreeStepKeepsTheMarkerUntilTheDatabaseIsBack() throws {
        let fixture = try failedUpdate(previousTree: false)
        let aside = fixture.root.appendingPathComponent("held")
        try FileManager.default.moveItem(at: fixture.backup, to: aside)

        XCTAssertThrowsError(try fixture.rollBack(at: first))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.engine.path))
        XCTAssertEqual(try fixture.marker()?.rollingBack, true)
        XCTAssertEqual(try fixture.liveVersion(), 16)

        try FileManager.default.moveItem(at: aside, to: fixture.backup)
        let outcome = try fixture.rollBack(at: second)

        XCTAssertFalse(outcome.previousEngine)
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    func testARollbackCutOffBeforeTheMarkerWasClearedIsNotDiscardedAsStale() throws {
        let fixture = try failedUpdate(previousTree: true)
        try exchangeEngineDirectories(fixture.layout.backup, fixture.layout.engine)
        let replaced = fixture.root.appendingPathComponent("database-replaced-earlier")
        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: replaced, log: { _ in })

        let plan = try fixture.resumePlan()
        XCTAssertTrue(plan.finishRollback)
        XCTAssertFalse(plan.discardMarker)
        _ = try fixture.rollBack(at: second)

        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    func testARestoreCutOffAfterTheLiveStoreMovedAsideRunsAgainFromTheBackup() throws {
        let fixture = try failedUpdate(previousTree: true)
        let aside = fixture.root.appendingPathComponent("database-replaced-interrupted")
        try FileManager.default.createDirectory(at: aside, withIntermediateDirectories: false)
        try FileManager.default.moveItem(at: fixture.live, to: aside.appendingPathComponent(fixture.live.lastPathComponent))

        _ = try fixture.rollBack(at: first)

        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertEqual(try EngineDatabaseSchema.read(database: aside.appendingPathComponent(fixture.live.lastPathComponent)), 16)
    }

    /// The whole rollback run twice: the second run changes nothing.
    func testRepeatingAFinishedRollbackChangesNothing() throws {
        let fixture = try failedUpdate(previousTree: true)
        _ = try fixture.rollBack(at: first)
        let before = try fixture.snapshot()

        try fixture.layout.withdrawFailedTree()
        try fixture.layout.restorePreviousTree()
        XCTAssertThrowsError(try fixture.rollBack(at: second)) {
            XCTAssertEqual($0 as? EngineRollbackError, .noRollback)
        }

        XCTAssertEqual(try fixture.snapshot(), before)
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertEqual(try fixture.liveVersion(), 15)
    }

    func testABackupNotAtTheRecordedVersionIsNeverRestored() throws {
        let fixture = try failedUpdate(previousTree: true)
        try FileManager.default.removeItem(at: fixture.backup)
        try EngineRollbackFixture.writeStore(fixture.backup, version: 14, note: "an older backup")

        XCTAssertThrowsError(try fixture.rollBack(at: first)) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupUnusable(expected: 15, found: 14))
        }

        XCTAssertEqual(try fixture.liveVersion(), 16, "the live store is not moved aside for a backup that cannot verify")
        XCTAssertEqual(try fixture.marker()?.rollingBack, true)
        XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.backup.path))
        XCTAssertFalse(fixture.layout.hasEngineTree)
        XCTAssertTrue(fixture.layout.hasPreviousTreeAside)
        XCTAssertEqual(try fixture.replacedFolders(), [])
        XCTAssertTrue(try fixture.resumePlan().finishRollback)
    }

    func testAMissingBackupIsAFailureThatKeepsTheStoreAndTheMarker() throws {
        let fixture = try failedUpdate(previousTree: true)
        try FileManager.default.removeItem(at: fixture.backup)

        XCTAssertThrowsError(try fixture.rollBack(at: first)) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupMissing)
        }

        XCTAssertEqual(try fixture.liveVersion(), 16)
        XCTAssertEqual(try fixture.marker()?.rollingBack, true)
        XCTAssertFalse(fixture.layout.hasEngineTree)
    }

    func testAFailedFirstInstallOverASeededDatabaseStillRestoresIt() throws {
        let fixture = try failedUpdate(previousTree: false)
        XCTAssertEqual(fixture.backup.lastPathComponent, "maxd-previous.sqlite3")

        let outcome = try fixture.rollBack(at: first)

        XCTAssertFalse(outcome.previousEngine)
        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.engine.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.backup.path))
        XCTAssertFalse(fixture.layout.hasInstallMarker)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.backup.path))
    }

    func testAnUnmigratedDatabaseIsLeftAlone() throws {
        let fixture = try failedUpdate(previousTree: true)
        try FileManager.default.removeItem(at: fixture.live)
        try EngineRollbackFixture.writeStore(fixture.live, version: 15, note: "never migrated")

        let outcome = try fixture.rollBack(at: first)

        XCTAssertNil(outcome.replacedDatabase)
        XCTAssertEqual(try fixture.replacedFolders(), [])
        XCTAssertEqual(fixture.layout.build, "1")
    }

    private func failedUpdate(previousTree: Bool) throws -> EngineRollbackFixture {
        try EngineRollbackFixture.failedUpdate(previousTree: previousTree, in: self, at: first)
    }
}
#endif
