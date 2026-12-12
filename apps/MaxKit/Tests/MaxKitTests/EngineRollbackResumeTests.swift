#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// Task 347, review fixes: a rollback resumed at a later launch follows the progress the marker
/// records, never restores twice, and never lets an unreadable file stop or erase it.
final class EngineRollbackResumeTests: XCTestCase {
    private let first = Date(timeIntervalSince1970: 1_797_000_000)
    private let second = Date(timeIntervalSince1970: 1_797_000_600)
    private let third = Date(timeIntervalSince1970: 1_797_001_200)

    /// A state only the earlier order (database first) could leave: the backup went back while the
    /// failed tree stayed in place, and the failed engine migrated the store again.
    func testTheStateTheOldOrderAllowedKeepsTheNewerStoreAside() throws {
        let fixture = try failedUpdate(previousTree: true)
        let earlier = fixture.root.appendingPathComponent("database-replaced-earlier")
        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: earlier, log: { _ in })
        try EngineRollbackFixture.writeStore(fixture.live, version: 16, note: "a newer note from the owner")

        let outcome = try fixture.rollBack(at: second)

        let replaced = try XCTUnwrap(outcome.replacedDatabase)
        XCTAssertNotEqual(replaced, earlier)
        XCTAssertEqual(try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: replaced)), 16)
        XCTAssertEqual(try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: earlier)), 16)
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// The earlier order cut off after its database step, the store not migrated again.
    func testARestoredStoreWithTheFailedTreeStillInPlaceIsNotRestoredTwice() throws {
        let fixture = try failedUpdate(previousTree: true)
        let earlier = fixture.root.appendingPathComponent("database-replaced-earlier")
        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: earlier, log: { _ in })

        let outcome = try fixture.rollBack(at: second)

        XCTAssertNil(outcome.replacedDatabase, "a store at the recorded version is not restored twice")
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-earlier"])
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// Review finding 2: a restore whose store did not verify blocks at every launch, never
    /// restores again, and never clears the marker; above or below the recorded version alike.
    func testAResumeAfterAFailedVerifyStaysBlocked() throws {
        for found in [14, 17] {
            let fixture = try restoredButNotVerified()
            try EngineRollbackFixture.writeStore(fixture.live, version: found, note: "after the restore")
            let marker = try fixture.marker()
            let before = try fixture.snapshot()

            for now in [second, third] {
                XCTAssertThrowsError(try fixture.rollBack(at: now)) {
                    XCTAssertEqual($0 as? EngineRollbackError, .databaseNotRestored(expected: 15, found: found))
                }
                XCTAssertEqual(try fixture.snapshot(), before, "found \(found)")
            }
            XCTAssertEqual(try fixture.marker(), marker)
            XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.backup.path))
            XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        }
    }

    /// Review finding 2: a verified restore whose pass died before the marker was cleared.
    func testAVerifiedRestoreIsNotRunAgain() throws {
        let fixture = try restoredButNotVerified()
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).databaseRestoreVerified())

        let outcome = try fixture.rollBack(at: second)

        XCTAssertNil(outcome.replacedDatabase)
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    func testAVerifiedRestoreWhoseStoreMovedAgainBlocks() throws {
        let fixture = try restoredButNotVerified()
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).databaseRestoreVerified())
        try EngineRollbackFixture.writeStore(fixture.live, version: 16, note: "migrated again")

        XCTAssertThrowsError(try fixture.rollBack(at: second)) {
            XCTAssertEqual($0 as? EngineRollbackError, .databaseNotRestored(expected: 15, found: 16))
        }
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertEqual(try fixture.marker()?.databaseRestored, true)
    }

    /// Review finding 3: an unreadable live store is what most needs its backup.
    func testAnUnreadableLiveStoreIsRestoredFromAGoodBackup() throws {
        let fixture = try failedUpdate(previousTree: true)
        let garbage = Data(repeating: 0x5A, count: 4096)
        try garbage.write(to: fixture.live)
        var lines: [String] = []

        let outcome = try EngineRollback(layout: fixture.layout).run(now: second) { lines.append($0) }

        XCTAssertEqual(try fixture.liveVersion(), 15)
        let replaced = try XCTUnwrap(outcome.replacedDatabase)
        XCTAssertEqual(try Data(contentsOf: EngineDatabaseSchema.store(in: replaced)), garbage)
        XCTAssertTrue(lines.contains { $0.contains("could not read the live database") }, "\(lines)")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    func testAnUnreadableLiveStoreWithAnUnusableBackupIsLeftAlone() throws {
        let fixture = try failedUpdate(previousTree: true)
        try Data(repeating: 0x5A, count: 4096).write(to: fixture.live)
        try Data(repeating: 0x00, count: 4096).write(to: fixture.backup)

        XCTAssertThrowsError(try fixture.rollBack(at: second)) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupUnusable(expected: 15, found: nil))
        }
        XCTAssertEqual(try Data(contentsOf: fixture.live), Data(repeating: 0x5A, count: 4096))
        XCTAssertEqual(try fixture.replacedFolders(), [])
    }

    /// Review finding 2: the replaced folder is recorded before the first file moves, so a restore
    /// cut off between the main file and its log keeps both in one folder.
    func testARestoreCutOffAfterTheMainFileMovedKeepsTheReplacedFilesTogether() throws {
        let fixture = try failedUpdate(previousTree: true)
        let log = Data("the failed engine's log".utf8)
        try log.write(to: URL(fileURLWithPath: fixture.live.path + "-wal"))
        try fixture.layout.withdrawFailedTree()
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).restoringDatabase(into: folder.lastPathComponent))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        try FileManager.default.moveItem(at: fixture.live, to: EngineDatabaseSchema.store(in: folder))

        _ = try fixture.rollBack(at: second)

        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertEqual(try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: folder)), 16)
        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: EngineDatabaseSchema.store(in: folder).path + "-wal")), log)
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.live.path + "-wal"))
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// Cut off after the backup's log moved in, before its main file: the replaced log stays.
    func testARestoreCutOffAfterTheBackupLogMovedInKeepsTheReplacedLog() throws {
        let fixture = try failedUpdate(previousTree: true)
        let backupLog = Data("the backup's log".utf8)
        let replacedLog = Data("the failed engine's log".utf8)
        try backupLog.write(to: URL(fileURLWithPath: fixture.backup.path + "-wal"))
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        try FileManager.default.moveItem(at: fixture.live, to: EngineDatabaseSchema.store(in: folder))
        try replacedLog.write(to: URL(fileURLWithPath: EngineDatabaseSchema.store(in: folder).path + "-wal"))
        try backupLog.write(to: URL(fileURLWithPath: fixture.live.path + "-wal"))

        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: folder, log: { _ in })

        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: EngineDatabaseSchema.store(in: folder).path + "-wal")), replacedLog)
        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: fixture.live.path + "-wal")), backupLog)
        XCTAssertEqual(try Data(contentsOf: fixture.live), try Data(contentsOf: fixture.backup))
    }

    /// Review finding 4: an unreadable marker is never read as none, so it is never discarded.
    func testAnUnreadableMarkerIsKeptAndStopsTheRollback() throws {
        let fixture = try failedUpdate(previousTree: true)
        try Data("not json".utf8).write(to: fixture.layout.installMarkerURL)

        XCTAssertThrowsError(try fixture.layout.readInstallMarker())
        XCTAssertThrowsError(try fixture.rollBack(at: second)) {
            XCTAssertNotEqual($0 as? EngineRollbackError, .noRollback)
        }
        XCTAssertEqual(try Data(contentsOf: fixture.layout.installMarkerURL), Data("not json".utf8))
        XCTAssertTrue(fixture.layout.isPending)
        XCTAssertEqual(try fixture.liveVersion(), 16)
    }

    /// A relaunch after the previous tree came back finds only the marker left: it is cleared
    /// without stopping the engine that may already run on the restored store. Any other state
    /// needs the full pass with MaxAgent stopped.
    func testOnlyAMarkerLeftIsSettledWithoutStoppingTheEngine() throws {
        let restored = try restoredButNotVerified()
        XCTAssertNil(try EngineRollback(layout: restored.layout).settle { _ in })
        try restored.layout.writeInstallMarker(try XCTUnwrap(restored.marker()).databaseRestoreVerified())
        XCTAssertNil(try EngineRollback(layout: restored.layout).settle { _ in }, "the previous tree is still aside")
        XCTAssertTrue(restored.layout.hasInstallMarker)

        try restored.layout.restorePreviousTree()
        try EngineRollbackFixture.writeStore(restored.live, version: 15, note: "written by the previous engine")
        let before = try restored.snapshot()
        let outcome = try XCTUnwrap(try EngineRollback(layout: restored.layout).settle { _ in })

        XCTAssertTrue(outcome.previousEngine)
        XCTAssertFalse(restored.layout.hasInstallMarker)
        var after = try restored.snapshot()
        after[".engine-install-verifying"] = before[".engine-install-verifying"]
        XCTAssertEqual(after, before, "nothing but the marker changes")
    }

    /// Each step run twice: the repeat changes nothing.
    func testEachStepRepeatedChangesNothing() throws {
        let fixture = try failedUpdate(previousTree: true)
        for step in [fixture.layout.withdrawFailedTree, fixture.layout.restorePreviousTree, fixture.layout.parkPreviousTree] {
            try step()
            let afterStep = try fixture.snapshot()
            try step()
            XCTAssertEqual(try fixture.snapshot(), afterStep)
        }

        let restored = try restoredButNotVerified()
        let verified = try XCTUnwrap(restored.marker()).databaseRestoreVerified()
        try restored.layout.writeInstallMarker(verified)
        let afterRecord = try restored.snapshot()
        try restored.layout.writeInstallMarker(verified)
        XCTAssertEqual(try restored.snapshot(), afterRecord)

        _ = try restored.rollBack(at: second)
        let afterClear = try restored.snapshot()
        try restored.layout.clearInstallMarker()
        XCTAssertEqual(try restored.snapshot(), afterClear)
    }

    private func failedUpdate(previousTree: Bool) throws -> EngineRollbackFixture {
        try EngineRollbackFixture.failedUpdate(previousTree: previousTree, in: self, at: first)
    }

    /// The failed tree is out of the start path and the backup moved in under
    /// `database-replaced-cut`; the pass died before the verdict on the restored store was recorded.
    private func restoredButNotVerified() throws -> EngineRollbackFixture {
        let fixture = try failedUpdate(previousTree: true)
        try fixture.layout.withdrawFailedTree()
        let marker = try XCTUnwrap(fixture.marker()).restoringDatabase(into: "database-replaced-cut")
        try fixture.layout.writeInstallMarker(marker)
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: folder, log: { _ in })
        return fixture
    }
}
#endif
