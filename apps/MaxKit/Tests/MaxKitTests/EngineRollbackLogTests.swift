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
