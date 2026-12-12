#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// Task 347, second review of PR 318: with the previous tree back before the database, an engine
/// could start while the store was moved aside, create a fresh store at the recorded version, and
/// have it recorded as the verified restore. No engine is in the start path while the store moves.
final class EngineRollbackOrderTests: XCTestCase {
    private let first = Date(timeIntervalSince1970: 1_797_000_000)
    private let second = Date(timeIntervalSince1970: 1_797_000_600)
    private let third = Date(timeIntervalSince1970: 1_797_001_200)

    /// Cut off inside the database step after the live main file moved aside: nothing is in the
    /// start path, and the resume finishes the restore with the owner's rows.
    func testARestoreCutOffWithTheStoreMissingHasNoEngineToStart() throws {
        let fixture = try failedUpdate(previousTree: true)
        let held = try hold(fixture.backup, in: fixture)
        XCTAssertThrowsError(try fixture.rollBack(at: first))
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).restoringDatabase(into: folder.lastPathComponent))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        try FileManager.default.moveItem(at: fixture.live, to: EngineDatabaseSchema.store(in: folder))

        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.live.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.engine.path), "no engine can start now")

        try FileManager.default.moveItem(at: held, to: fixture.backup)
        _ = try fixture.rollBack(at: second)

        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertEqual(
            try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: folder)),
            ["before the update", "written by the failed engine"]
        )
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// The window itself, in the state the earlier order could leave: the previous tree in the
    /// start path, the live main file moved into the recorded folder, and a fresh store at the
    /// recorded version that the previous engine created in its place. It is not the backup that
    /// was moved in, so it is never recorded as a verified restore.
    func testAFreshStoreInTheRestoreWindowIsNeverRecordedAsVerified() throws {
        let fixture = try failedUpdate(previousTree: true)
        try exchangeEngineDirectories(fixture.layout.backup, fixture.layout.engine)
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try fixture.layout.writeInstallMarker(try XCTUnwrap(fixture.marker()).restoringDatabase(into: folder.lastPathComponent))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        try FileManager.default.moveItem(at: fixture.live, to: EngineDatabaseSchema.store(in: folder))
        try EngineRollbackFixture.writeStore(fixture.live, version: 15, note: "a fresh store")

        XCTAssertThrowsError(try fixture.rollBack(at: second))

        XCTAssertEqual(try fixture.marker()?.databaseRestored, false)
        XCTAssertEqual(try fixture.rows(), ["a fresh store"])
        XCTAssertEqual(
            try EngineRollbackFixture.rows(in: EngineDatabaseSchema.store(in: folder)),
            ["before the update", "written by the failed engine"]
        )
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
    }

    /// Cut off between the verdict and the previous tree: verified, nothing in the start path.
    func testACutOffAfterTheVerdictPutsThePreviousTreeBack() throws {
        let fixture = try verifiedWithoutATree()

        _ = try fixture.rollBack(at: second)

        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertFalse(fixture.layout.hasInstallMarker)
        let finished = try fixture.snapshot()
        XCTAssertThrowsError(try fixture.rollBack(at: third))
        XCTAssertEqual(try fixture.snapshot(), finished)
    }

    /// Cut off between the previous tree and the marker: the previous engine may already run on
    /// the restored store and write to it. The marker clears with no second restore.
    func testACutOffAfterThePreviousTreeCameBackOnlyClearsTheMarker() throws {
        let fixture = try verifiedWithoutATree()
        try FileManager.default.moveItem(at: fixture.layout.backup, to: fixture.layout.engine)
        try EngineRollbackFixture.writeStore(fixture.live, version: 15, note: "written by the previous engine")

        let outcome = try fixture.rollBack(at: second)

        XCTAssertNil(outcome.replacedDatabase)
        XCTAssertEqual(try fixture.rows(), ["before the update", "written by the previous engine"])
        XCTAssertEqual(try fixture.replacedFolders(), ["database-replaced-cut"])
        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    /// The rename of the previous tree fails: the marker stays, the failure is visible, and a
    /// later pass puts the tree back.
    func testAFailedRenameOfThePreviousTreeKeepsTheMarkerAndResumes() throws {
        let fixture = try verifiedWithoutATree()
        try FileManager.default.setAttributes([.posixPermissions: 0o555], ofItemAtPath: fixture.root.path)
        addTeardownBlock { try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: fixture.root.path) }

        XCTAssertThrowsError(try fixture.rollBack(at: second))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.engine.path))
        XCTAssertEqual(try fixture.marker()?.databaseRestored, true)

        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: fixture.root.path)
        _ = try fixture.rollBack(at: third)

        XCTAssertEqual(fixture.layout.build, "1")
        XCTAssertFalse(fixture.layout.hasInstallMarker)
    }

    private func failedUpdate(previousTree: Bool) throws -> EngineRollbackFixture {
        try EngineRollbackFixture.failedUpdate(previousTree: previousTree, in: self, at: first)
    }

    private func hold(_ file: URL, in fixture: EngineRollbackFixture) throws -> URL {
        let held = fixture.root.appendingPathComponent("held")
        try FileManager.default.moveItem(at: file, to: held)
        return held
    }

    /// The failed tree renamed out of the start path, the previous one in `engine.old`, the backup
    /// moved in under `database-replaced-cut` and the restore recorded as verified.
    private func verifiedWithoutATree() throws -> EngineRollbackFixture {
        let fixture = try failedUpdate(previousTree: true)
        let discard = fixture.root.appendingPathComponent(".engine-discard-" + UUID().uuidString)
        try FileManager.default.moveItem(at: fixture.layout.engine, to: discard)
        let marker = try XCTUnwrap(fixture.marker()).restoringDatabase(into: "database-replaced-cut")
        let folder = fixture.root.appendingPathComponent("database-replaced-cut")
        try EngineDatabaseRestore(root: fixture.root).restore(backup: fixture.backup, into: folder, log: { _ in })
        try fixture.layout.writeInstallMarker(marker.databaseRestoreVerified())
        return fixture
    }
}
#endif
