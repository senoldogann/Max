#if os(macOS)
import Darwin
import Foundation
import XCTest
@testable import MaxKit

final class EngineInstallLayoutTests: XCTestCase {
    func testFreshInstallAndUpdateKeepsPreviousTreeUntilVerified() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        XCTAssertTrue(layout.isPending)
        XCTAssertEqual(layout.build, "1")
        try layout.finish()

        try layout.activate(stage(layout, build: "2"))
        XCTAssertEqual(layout.build, "2")
        XCTAssertTrue(layout.isPending)
        XCTAssertTrue(FileManager.default.fileExists(atPath: layout.backup.path))
        try layout.finish()
        XCTAssertFalse(layout.isPending)
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.backup.path))
    }

    func testRelaunchCanRollBackAnUnverifiedUpdate() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        try layout.activate(stage(layout, build: "2"))
        let relaunched = EngineInstallLayout(root: layout.root)

        XCTAssertTrue(relaunched.isPending)
        XCTAssertTrue(try rollBackTrees(relaunched))
        XCTAssertFalse(relaunched.isPending)
        XCTAssertEqual(relaunched.build, "1")
    }

    func testCrashBetweenExchangeAndMovingBackupRecoversPreviousVersion() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        try FileManager.default.moveItem(at: stage(layout, build: "2"), to: layout.candidate)
        XCTAssertEqual(
            renameatx_np(AT_FDCWD, layout.candidate.path, AT_FDCWD, layout.engine.path, UInt32(RENAME_SWAP)),
            0
        )

        let relaunched = EngineInstallLayout(root: layout.root)
        XCTAssertTrue(relaunched.isPending)
        XCTAssertTrue(try rollBackTrees(relaunched))
        XCTAssertFalse(relaunched.isPending)
        XCTAssertEqual(relaunched.build, "1")
    }

    func testUnverifiedFirstInstallIsRemovedOnRollback() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))

        XCTAssertFalse(try rollBackTrees(layout))
        XCTAssertFalse(layout.isPending)
        XCTAssertNil(layout.build)
    }

    /// Task 347: a second rollback after the first had finished swapped the failed tree back in,
    /// so a rollback cut off after the tree step could not simply be repeated.
    func testRepeatingARollbackLeavesThePreviousTreeInPlace() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        try layout.activate(stage(layout, build: "2"))

        XCTAssertTrue(try rollBackTrees(layout))
        XCTAssertTrue(try rollBackTrees(EngineInstallLayout(root: layout.root)))
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.isPending)
    }

    /// Task 347 review: the failed tree leaves the start path first, under a discard name, and
    /// the previous tree waits in `engine.old`; with nothing at `engine`, MaxAgent cannot start.
    func testTheFailedTreeLeavesTheStartPathBeforeThePreviousTreeComesBack() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        try layout.activate(stage(layout, build: "2"))

        try layout.withdrawFailedTree()
        try layout.withdrawFailedTree()
        XCTAssertFalse(layout.hasEngineTree)
        XCTAssertFalse(layout.hasFailedTree)
        XCTAssertTrue(layout.hasPreviousTreeAside)
        XCTAssertEqual(try discarded(layout).count, 1, "the failed tree is kept under one discard name")

        try layout.restorePreviousTree()
        try layout.restorePreviousTree()
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.hasPreviousTreeAside)

        try layout.parkPreviousTree()
        try layout.parkPreviousTree()
        XCTAssertFalse(layout.hasEngineTree)
        XCTAssertTrue(layout.hasPreviousTreeAside)
    }

    /// An earlier head of this branch swapped the trees, leaving the failed one in `engine.old`.
    func testAFailedTreeSwappedIntoTheBackupIsWithdrawnToo() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        try layout.activate(stage(layout, build: "2"))
        try exchangeEngineDirectories(layout.backup, layout.engine)
        XCTAssertTrue(layout.hasFailedTree)

        try layout.withdrawFailedTree()
        XCTAssertFalse(layout.hasFailedTree)
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.backup.path))
    }

    func testRepeatingAFirstInstallRollbackLeavesNothingBehind() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))

        XCTAssertFalse(try rollBackTrees(layout))
        XCTAssertFalse(try rollBackTrees(layout))
        XCTAssertFalse(layout.hasEngineTree)
        XCTAssertEqual(try discarded(layout).count, 1, "left for the cleanup of abandoned stages")
    }

    private func rollBackTrees(_ layout: EngineInstallLayout) throws -> Bool {
        try layout.withdrawFailedTree()
        try layout.restorePreviousTree()
        return layout.hasEngineTree
    }

    private func discarded(_ layout: EngineInstallLayout) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: layout.root.path).filter { $0.hasPrefix(".engine-discard-") }
    }

    func testDanglingDevelopmentSymlinkIsNeverReplaced() throws {
        let layout = try makeLayout()
        let target = layout.root.appendingPathComponent("missing-checkout")
        try FileManager.default.createSymbolicLink(at: layout.engine, withDestinationURL: target)

        XCTAssertTrue(layout.isDevelopment)
        let staged = try stage(layout, build: "1")
        XCTAssertThrowsError(try layout.activate(staged))
        XCTAssertEqual(
            try FileManager.default.destinationOfSymbolicLink(atPath: layout.engine.path),
            target.path
        )
    }

    func testPendingInstallKeepsBackupPathAcrossAppRestart() throws {
        let layout = try makeLayout()
        let candidate = try stage(layout, build: "2")
        let backup = layout.root.appendingPathComponent("backups/maxd-1.sqlite3")
        try layout.recordDatabaseBackup(backup, in: candidate)
        try layout.activate(candidate)

        XCTAssertEqual(EngineInstallLayout(root: layout.root).databaseBackup, backup)
    }

    func testFailedBuildSurvivesRelaunchAndCanBeClearedForExplicitRetry() throws {
        let layout = try makeLayout()
        try layout.recordFailedBuild("2")
        let reopened = EngineInstallLayout(root: layout.root)
        XCTAssertEqual(reopened.failedBuild, "2")

        try reopened.clearFailedBuild()
        XCTAssertNil(layout.failedBuild)
    }

    func testAnUpdateDoesNotReplaceTheTreeWhileTheDataDirectoryIsBusy() throws {
        let layout = try makeLayout()
        try layout.activate(stage(layout, build: "1"))
        try layout.finish()
        let staged = try stage(layout, build: "2")

        let otherEngine = try holdDataDirectoryLock(layout)
        defer { close(otherEngine) }

        XCTAssertThrowsError(try layout.activate(staged) {
            XCTFail("No backup or marker may be written while the directory is busy")
        }) { error in
            XCTAssertEqual(error as? EngineLayoutError, .busy)
        }
        XCTAssertEqual(layout.build, "1")
        XCTAssertFalse(layout.isPending)
        XCTAssertTrue(FileManager.default.fileExists(atPath: staged.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.backup.path))
    }

    func testRollbackDoesNotExchangeTheTreesWhileTheDataDirectoryIsBusy() throws {
        let now = Date(timeIntervalSince1970: 1_798_000_000)
        let fixture = try EngineRollbackFixture.failedUpdate(previousTree: true, in: self, at: now)
        let layout = fixture.layout
        let rollback = EngineRollback(layout: layout)
        let before = try fixture.snapshot()

        do {
            let otherEngine = try holdDataDirectoryLock(layout)
            defer { close(otherEngine) }

            XCTAssertThrowsError(try rollback.run(
                now: now,
                beforeRollback: { XCTFail("No failed-build receipt or marker may be written while busy") },
                log: { _ in }
            )) { error in
                XCTAssertEqual(error as? EngineLayoutError, .busy)
            }
            XCTAssertThrowsError(try rollback.run(now: now) { _ in }) { error in
                XCTAssertEqual(error as? EngineLayoutError, .busy)
            }
            XCTAssertThrowsError(try rollback.run(starting: "2", now: now) { _ in }) { error in
                XCTAssertEqual(error as? EngineLayoutError, .busy)
            }
            XCTAssertEqual(try fixture.snapshot(), before)
            XCTAssertEqual(layout.build, "2")
            XCTAssertTrue(layout.isPending)
        }

        XCTAssertTrue(try rollback.run(now: now) { _ in }.previousEngine)
        XCTAssertEqual(layout.build, "1")
        XCTAssertEqual(try fixture.rows(), ["before the update"])
        XCTAssertNil(try fixture.marker())
    }

    func testInstallerHoldsTheLeaseDuringTheSwapAndReleasesItForTheNextEngine() throws {
        let layout = try makeLayout()
        let staged = try stage(layout, build: "2")

        try layout.activate(staged) {
            // The next maxd would open a new descriptor, not share one.
            do {
                let unexpected = try holdDataDirectoryLock(layout)
                close(unexpected)
                XCTFail("The lease must be held during activation")
            } catch {
                XCTAssertEqual((error as? POSIXError)?.code.rawValue, EWOULDBLOCK)
            }
        }

        let nextEngine = try holdDataDirectoryLock(layout)
        defer { close(nextEngine) }
        XCTAssertEqual(layout.build, "2")
    }

    func testInvalidLeasePathIsAnErrorRatherThanBusy() throws {
        let layout = try makeLayout()
        let staged = try stage(layout, build: "2")
        let symlink = layout.root.appendingPathComponent("maxd.lock")
        try FileManager.default.createSymbolicLink(at: symlink, withDestinationURL: staged)
        XCTAssertThrowsError(try layout.activate(staged)) { error in
            XCTAssertEqual((error as? POSIXError)?.code.rawValue, ELOOP)
        }
        XCTAssertNil(layout.build)
    }

    /// The other owner has its own open file description, just like maxd.
    private func holdDataDirectoryLock(_ layout: EngineInstallLayout) throws -> Int32 {
        let path = layout.root.appendingPathComponent("maxd.lock").path
        let descriptor = open(path, O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_RDWR, 0o600)
        guard descriptor >= 0 else {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
        guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else {
            let error = POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
            close(descriptor)
            throw error
        }
        return descriptor
    }

    private func makeLayout() throws -> EngineInstallLayout {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return EngineInstallLayout(root: root)
    }

    private func stage(_ layout: EngineInstallLayout, build: String) throws -> URL {
        let source = layout.root.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: source, withIntermediateDirectories: false)
        try layout.prepare(source, build: build)
        return source
    }
}
#endif
