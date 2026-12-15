#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// Task 347, re-check of PR 318: the restore is verified by comparing the live main file and
/// `-wal` with the backup's, so reading `user_version` through a read-only SQLite connection must
/// leave both untouched on a real WAL store; and a backup sidecar moved in before a cut-off must
/// never be filed beside the failed engine's store.
final class EngineRollbackLogTests: XCTestCase {
    private let first = Date(timeIntervalSince1970: 1_797_000_000)
    private let second = Date(timeIntervalSince1970: 1_797_000_600)

    func testABackupWithCommittedLogFramesIsRestoredAndVerified() throws {
        let fixture = try EngineRollbackFixture.failedUpdateFromALiveLog(in: self, at: first)

        try assertRestoredAndVerified(fixture)
        XCTAssertTrue(FileManager.default.fileExists(atPath: fixture.live.path + "-wal"))
    }

    func testABackupWithALogAndNoIndexIsRestoredAndVerified() throws {
        let fixture = try EngineRollbackFixture.failedUpdateFromALiveLog(in: self, at: first)
        try FileManager.default.removeItem(atPath: fixture.backup.path + "-shm")

        try assertRestoredAndVerified(fixture)
    }

    /// Task 394 (task 367 design review, decision 2): a payment Block that was still only
    /// in the `-wal` when the backup was taken must come back with the restore, byte for
    /// byte and row for row; a restore that drops the log loosens it to `inherit` and
    /// this test names the field. Byte checks run before any store is opened, because
    /// opening checkpoints the log; the backup's row is read from a copy for the same
    /// reason.
    func testABlockedPolicyInTheLogIsRestoredByteForByte() throws {
        let fixture = try EngineRollbackFixture.failedUpdateFromALiveLog(
            in: self, at: first, blockedPolicy: true
        )
        let expected = ["1", "2", "inherit", "inherit", "inherit", "block",
                        "inherit", "inherit", "inherit"]
        // The premise, pinned: the backup's main file alone still
        // reads the checkpointed `inherit` row, so the Block really
        // lives only in its `-wal`.
        let mainOnly = fixture.root.appendingPathComponent("backup-main-only.sqlite3")
        try FileManager.default.copyItem(at: fixture.backup, to: mainOnly)
        XCTAssertEqual(
            try EngineRollbackFixture.policyRow(in: mainOnly),
            ["1", "1", "inherit", "inherit", "inherit", "inherit",
             "inherit", "inherit", "inherit"]
        )

        let outcome = try fixture.rollBack(at: second)

        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
        XCTAssertEqual(fixture.layout.build, "1")
        for suffix in ["", "-wal"] {
            XCTAssertTrue(
                FileManager.default.fileExists(atPath: fixture.backup.path + suffix),
                "backup\(suffix) is missing"
            )
            XCTAssertTrue(
                FileManager.default.fileExists(atPath: fixture.live.path + suffix),
                "live\(suffix) is missing"
            )
            XCTAssertTrue(
                FileManager.default.contentsEqual(
                    atPath: fixture.live.path + suffix, andPath: fixture.backup.path + suffix
                ),
                "live\(suffix) differs from the backup"
            )
        }
        // No `-shm` in the copy: it is a rebuildable index, and the
        // backup's may have been rewritten by the rollback's reads.
        let backupCopy = fixture.root.appendingPathComponent("backup-copy.sqlite3")
        for suffix in ["", "-wal"] {
            try FileManager.default.copyItem(
                atPath: fixture.backup.path + suffix, toPath: backupCopy.path + suffix
            )
        }
        XCTAssertEqual(try EngineRollbackFixture.policyRow(in: backupCopy), expected)
        XCTAssertEqual(try EngineRollbackFixture.policyRow(in: fixture.live), expected)
    }

    /// Re-check finding 2: the failed engine closed cleanly (no `-wal`), the backup has one, and the
    /// pass was cut off after the backup's `-shm` and `-wal` moved in and before its main file did.
    func testABackupLogMovedInBeforeACutOffIsNeverFiledAsTheFailedEngines() throws {
        let fixture = try EngineRollbackFixture.failedUpdateFromALiveLog(in: self, at: first)
        try fixture.layout.withdrawFailedTree()
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).restoringDatabase(into: folder.lastPathComponent))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        // maxd's SQLite deletes its log on a clean close; the system SQLite these tests write with
        // keeps empty ones, so they are taken away to model a failed set without sidecars.
        if FileManager.default.fileExists(atPath: fixture.live.path + "-wal") {
            XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: fixture.live.path + "-wal")).count, 0)
        }
        for suffix in ["-wal", "-shm"] where FileManager.default.fileExists(atPath: fixture.live.path + suffix) {
            try FileManager.default.removeItem(atPath: fixture.live.path + suffix)
        }
        try FileManager.default.moveItem(at: fixture.live, to: EngineDatabaseSchema.store(in: folder))
        for suffix in ["-shm", "-wal"] {
            try FileManager.default.copyItem(atPath: fixture.backup.path + suffix, toPath: fixture.live.path + suffix)
        }

        _ = try fixture.rollBack(at: second)

        let replaced = EngineDatabaseSchema.store(in: folder).path
        XCTAssertFalse(FileManager.default.fileExists(atPath: replaced + "-wal"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: replaced + "-shm"))
        XCTAssertEqual(try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: folder)),
                       ["before the update", "written by the failed engine"])
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// The pass reaches the marker clear; the live main file and log are still the backup's bytes
    /// after every read the rollback made; the row that lived only in the log is in the store.
    private func assertRestoredAndVerified(_ fixture: EngineRollbackFixture) throws {
        let outcome = try fixture.rollBack(at: second)

        XCTAssertNotNil(outcome.replacedDatabase)
        XCTAssertFalse(fixture.layout.hasInstallMarker)
        XCTAssertEqual(fixture.layout.build, "1")
        for suffix in ["", "-wal"] {
            let present = FileManager.default.fileExists(atPath: fixture.backup.path + suffix)
            XCTAssertEqual(FileManager.default.fileExists(atPath: fixture.live.path + suffix), present, suffix)
            if present {
                XCTAssertTrue(
                    FileManager.default.contentsEqual(atPath: fixture.live.path + suffix, andPath: fixture.backup.path + suffix),
                    "live\(suffix) differs from the backup"
                )
            }
        }
        XCTAssertEqual(try fixture.liveVersion(), 15)
        XCTAssertEqual(try fixture.rows(), ["before the update"])
    }
}
#endif
