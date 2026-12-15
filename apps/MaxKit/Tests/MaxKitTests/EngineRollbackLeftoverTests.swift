#if os(macOS)
import Foundation
import Darwin
import XCTest
@testable import MaxKit

final class EngineRollbackLeftoverTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_798_000_000)

    /// Task 357: the old installer exchanged trees before restoring the database.
    func testLegacyInterruptedRollbackRestoresThePreviousStore() throws {
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: true, in: self, at: now)
        let layout = fixture.layout
        try exchangeEngineDirectories(layout.engine, layout.backup)
        try layout.recordFailedBuild("2")
        try Data(#"{"build":"2","databaseVersion":15}"#.utf8)
            .write(to: layout.installMarkerURL, options: .atomic)
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.isPending)
        XCTAssertEqual(try fixture.liveVersion(), 16)

        let plan = try fixture.resumePlan()
        XCTAssertTrue(plan.finishRollback)
        guard plan.finishRollback else { return }
        _ = try EngineRollback(layout: layout).run(starting: nil, now: now) { _ in }

        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.hasInstallMarker)
    }

    /// Task 357: with no pre-update store, keep the first store outside the engine's live path.
    func testRollbackPreservesANewStoreWithoutLeavingItLive() throws {
        let layout = try makeLayout(previousTree: true)
        try layout.activate(EngineRollbackFixture.stage(layout, build: "2"))
        try layout.writeInstallMarker(EngineInstallMarker(
            build: "2", databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
        ))
        let live = EngineDatabaseSchema.store(in: layout.root)
        try EngineRollbackFixture.writeStore(live, version: 16, note: "created by the failed update")

        let result = try rollback(layout)
        XCTAssertTrue(result.previousEngine)
        XCTAssertFalse(FileManager.default.fileExists(atPath: live.path))
        let moved = try XCTUnwrap(result.replacedDatabase)
        XCTAssertEqual(try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: moved)),
                       ["created by the failed update"])
        XCTAssertFalse(layout.hasInstallMarker)
    }

    /// Task 357: an older app's pending tree can name a valid backup even without an install marker.
    func testMarkerlessPendingTreeRestoresItsReceiptedBackup() throws {
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: true, in: self, at: now)
        let layout = fixture.layout
        try layout.clearInstallMarker()
        _ = try EngineRollback(layout: layout).run(starting: "2", now: now) { _ in }
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.hasInstallMarker)
    }

    /// Task 357: a rollback should collect old installer-owned discards without deleting recovery data.
    func testSuccessfulRollbackCollectsOnlyStaleDiscardDirectories() throws {
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: false, in: self, at: now)
        let layout = fixture.layout
        let stale = try makeDiscard(in: layout.root, modified: now.addingTimeInterval(-172_800))
        let recent = try makeDiscard(in: layout.root, modified: now)
        let retained = layout.root.appendingPathComponent("database-replaced-owner-copy")
        try FileManager.default.createDirectory(at: retained, withIntermediateDirectories: false)
        try EngineRollbackFixture.writeStore(
            EngineDatabaseSchema.store(in: retained), version: 13, note: "retained data"
        )

        let result = try rollback(layout)
        XCTAssertFalse(result.previousEngine)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: layout.root.path)
            .filter { $0.hasPrefix(".engine-discard-") }.count, 2, "recent and newly withdrawn engine trees remain")
        XCTAssertFalse(FileManager.default.fileExists(atPath: stale.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: recent.path))
        XCTAssertEqual(try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: retained)), ["retained data"])
        XCTAssertFalse(layout.hasInstallMarker)
    }

    func testFreshRollbackRecordsTheMatchingMarkerWhileHoldingTheDataLease() throws {
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: true, in: self, at: now)
        let layout = fixture.layout
        let stale = EngineInstallMarker(build: "unrelated", databaseVersion: 1, databaseBackup: "maxd-unrelated.sqlite3",
                                        rollingBack: false)
        try layout.writeInstallMarker(stale)
        let rollback = EngineRollback(layout: layout)
        XCTAssertEqual(rollback.existingBackup(starting: "2")?.path, fixture.backup.path)

        var observed = false
        _ = try rollback.run(starting: "2", now: now) { line in
            guard line.hasPrefix("Recorded the rollback") else { return }
            observed = true
            do {
                let marker = try XCTUnwrap(layout.readInstallMarker())
                XCTAssertTrue(marker.rollingBack)
                XCTAssertEqual(marker.build, "2")
                XCTAssertEqual(marker.databaseBackup, fixture.backup.lastPathComponent)
                XCTAssertEqual(layout.build, "2", "the marker precedes any tree move")
                let fd = open(layout.root.appendingPathComponent("maxd.lock").path, O_RDWR)
                XCTAssertGreaterThanOrEqual(fd, 0)
                guard fd >= 0 else { return }
                defer { close(fd) }
                let result = flock(fd, LOCK_EX | LOCK_NB)
                let code = errno
                XCTAssertEqual(result, -1)
                XCTAssertEqual(code, EWOULDBLOCK)
            } catch {
                XCTFail("Could not inspect the initial rollback marker: \(error)")
            }
        }
        XCTAssertTrue(observed)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
    }

    func testAMissingMarkerAndReceiptDoNotAuthorizeMovingAnExistingStore() throws {
        let layout = try makeLayout(previousTree: true)
        try layout.activate(EngineRollbackFixture.stage(layout, build: "2"))
        let live = EngineDatabaseSchema.store(in: layout.root)
        try EngineRollbackFixture.writeStore(live, version: 16, note: "unknown origin")
        XCTAssertThrowsError(try EngineRollback(layout: layout).run(starting: "2", now: now) { _ in }) {
            XCTAssertEqual($0 as? EngineRollbackError, .databaseOriginUnknown)
        }
        XCTAssertEqual(try EngineRollbackFixture.rows(in: live), ["unknown origin"])
        XCTAssertFalse(layout.hasEngineTree, "neither engine should start on an unverified store")
        XCTAssertTrue(try XCTUnwrap(layout.readInstallMarker()).rollingBack)
    }

    func testAPFSFlushAcceptsAFileAndDirectoryAndReportsAMissingPath() throws {
        let layout = try makeLayout(previousTree: false)
        let file = layout.root.appendingPathComponent("flush-fixture")
        try Data("scratch".utf8).write(to: file)
        try flushEngineFile(file)
        try flushEngineDirectory(layout.root)
        XCTAssertThrowsError(try flushEngineFile(layout.root.appendingPathComponent("missing"))) { error in
            XCTAssertEqual((error as NSError).domain, NSPOSIXErrorDomain)
            XCTAssertEqual((error as NSError).code, Int(ENOENT))
        }
    }

    /// Task 357 review: the previous engine may already have created a new store before the journal clears.
    func testResumedRollbackNeverArchivesThePreviousEnginesNewStore() throws {
        let layout = try makeLayout(previousTree: true)
        try layout.activate(EngineRollbackFixture.stage(layout, build: "2"))
        try layout.writeInstallMarker(EngineInstallMarker(
            build: "2", databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
        ))
        let live = EngineDatabaseSchema.store(in: layout.root)
        try EngineRollbackFixture.writeStore(live, version: 16, note: "created by the failed update")

        let rollback = EngineRollback(layout: layout)
        var archivedMarker: EngineInstallMarker?
        let outcome = try rollback.run(starting: nil, now: now) { line in
            if line.hasPrefix("Preserved the new database") { archivedMarker = try? layout.readInstallMarker() }
        }
        let marker = try XCTUnwrap(archivedMarker)
        XCTAssertTrue(marker.databaseRestored, "record the archive before putting the engine back")
        let archived = try XCTUnwrap(outcome.replacedDatabase)
        XCTAssertEqual(layout.build, "1")

        // Recreate the disk state just before clearing the journal, then let the previous engine's
        // new store exist at the live path. No new rollback should touch either database.
        try layout.writeInstallMarker(marker)
        try EngineRollbackFixture.writeStore(live, version: 15, note: "written after recovery")

        XCTAssertNoThrow(try rollback.run(starting: nil, now: now) { _ in })
        XCTAssertEqual(layout.build, "1")
        XCTAssertEqual(try EngineRollbackFixture.rows(in: live), ["written after recovery"])
        XCTAssertEqual(
            try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: archived)), ["created by the failed update"]
        )
        XCTAssertFalse(layout.hasInstallMarker)
    }

    func testAnInterruptedLegacyRollbackDoesNotRestoreAGuessedBackup() throws {
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: true, in: self, at: now)
        let layout = fixture.layout
        try exchangeEngineDirectories(layout.engine, layout.backup)
        try FileManager.default.removeItem(at: layout.backup.appendingPathComponent(".max-database-backup"))
        try layout.recordFailedBuild("2")
        try Data(#"{"build":"2","databaseVersion":15}"#.utf8)
            .write(to: layout.installMarkerURL, options: .atomic)
        // The orphan backup has the predicted filename and the expected schema, but no receipt ties it to build 2.
        XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.backup.path))
        let rollback = EngineRollback(layout: layout)
        XCTAssertNil(rollback.existingBackup(starting: nil))
        var log: [String] = []
        XCTAssertThrowsError(try rollback.run(starting: nil, now: now) { log.append($0) }) {
            XCTAssertEqual($0 as? EngineRollbackError, .backupMissing)
        }
        XCTAssertTrue(log.contains { $0.contains("No recorded backup receipt") })
        XCTAssertEqual(try fixture.liveVersion(), 16)
        XCTAssertEqual(try fixture.rows(), ["before the update", "written by the failed engine"])
        XCTAssertTrue(layout.hasInstallMarker)
    }

    /// Task 357 R2: the old engine may create its first store before a no-op rollback journal is cleared.
    func testResumedRollbackWithoutAnArchiveKeepsThePreviousEnginesNewStore() throws {
        let layout = try makeLayout(previousTree: true)
        try layout.activate(EngineRollbackFixture.stage(layout, build: "2"))
        let live = EngineDatabaseSchema.store(in: layout.root)
        XCTAssertFalse(FileManager.default.fileExists(atPath: live.path))
        try layout.writeInstallMarker(EngineInstallMarker(
            build: "2", databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
        ))

        // Recreate the interrupted state: the failed engine never made a store; the previous engine
        // is back in the start path, but the old journal with no archive or verdict survived.
        try layout.withdrawFailedTree()
        try layout.restorePreviousTree()
        try EngineRollbackFixture.writeStore(live, version: 15, note: "written after recovery")

        let result = try EngineRollback(layout: layout).run(starting: nil, now: now) { _ in }
        XCTAssertEqual(layout.build, "1")
        XCTAssertTrue(result.previousEngine)
        XCTAssertNil(result.replacedDatabase)
        XCTAssertTrue(FileManager.default.fileExists(atPath: live.path))
        XCTAssertEqual(try EngineRollbackFixture.rows(in: live), ["written after recovery"])
        XCTAssertFalse(layout.hasInstallMarker)
    }

    func testRollbackRecordsThatThereWasNoStoreToMoveBeforeRestoringTheTree() throws {
        let layout = try makeLayout(previousTree: true)
        try layout.activate(EngineRollbackFixture.stage(layout, build: "2"))
        try layout.writeInstallMarker(EngineInstallMarker(
            build: "2", databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
        ))
        var persisted: EngineInstallMarker?
        let outcome = try EngineRollback(layout: layout).run(starting: nil, now: now) { line in
            guard line.hasPrefix("Recorded the completed absent-database") else { return }
            persisted = try? layout.readInstallMarker()
            XCTAssertFalse(layout.hasEngineTree, "record the no-op database verdict before reopening the start path")
        }
        let marker = try XCTUnwrap(persisted)
        XCTAssertTrue(marker.databaseRestored)
        XCTAssertNil(marker.databaseReplaced)
        XCTAssertTrue(outcome.previousEngine)
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.hasInstallMarker)
    }

    func testARecordedButMissingArchiveFolderDoesNotParkThePreviousTree() throws {
        let layout = try makeLayout(previousTree: true)
        let marker = EngineInstallMarker(
            build: "2", databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
        ).restoringDatabase(into: "database-replaced-missing")
        try layout.writeInstallMarker(marker)
        let live = EngineDatabaseSchema.store(in: layout.root)
        try EngineRollbackFixture.writeStore(live, version: 15, note: "retained")
        let result = try EngineRollback(layout: layout).run(starting: nil, now: now) { _ in }
        XCTAssertNil(result.replacedDatabase)
        XCTAssertEqual(layout.build, "1")
        XCTAssertEqual(try EngineRollbackFixture.rows(in: live), ["retained"])
        XCTAssertFalse(layout.hasInstallMarker)
    }

    private func makeLayout(previousTree: Bool) throws -> EngineInstallLayout {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let layout = EngineInstallLayout(root: root)
        if previousTree {
            try layout.activate(EngineRollbackFixture.stage(layout, build: "1"))
            try layout.finish()
        }
        return layout
    }

    private func makeDiscard(in root: URL, modified: Date) throws -> URL {
        let url = root.appendingPathComponent(".engine-discard-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: false)
        try FileManager.default.setAttributes([.modificationDate: modified], ofItemAtPath: url.path)
        return url
    }

    private func rollback(_ layout: EngineInstallLayout) throws -> EngineRollbackOutcome {
        try EngineRollback(layout: layout).run(now: now) { _ in }
    }
}
#endif
