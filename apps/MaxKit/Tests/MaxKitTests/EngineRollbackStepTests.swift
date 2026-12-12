import XCTest
@testable import MaxKit

/// Task 347: the order and the verdicts of a resumable rollback, decided from what is on disk.
final class EngineRollbackStepTests: XCTestCase {
    func testAMigratedDatabaseGoesBackBeforeTheTree() {
        XCTAssertEqual(engineRollbackStep(state(live: 16)), .restoreDatabase)
    }

    func testAMissingStoreIsRestoredAsWell() {
        XCTAssertEqual(engineRollbackStep(state(live: nil)), .restoreDatabase)
    }

    func testAVerifiedDatabaseLetsTheTreeGoBackThenTheMarker() {
        XCTAssertEqual(engineRollbackStep(state(live: 15)), .restoreTree)
        XCTAssertEqual(engineRollbackStep(state(live: 15, restored: true)), .restoreTree)
        XCTAssertEqual(engineRollbackStep(state(live: 15, treeInPlace: false)), .clearMarker)
    }

    func testARestoredDatabaseMustReportTheRecordedVersion() {
        XCTAssertEqual(
            engineRollbackStep(state(live: 14, restored: true)),
            .blocked(.databaseNotRestored(expected: 15, found: 14))
        )
        XCTAssertEqual(
            engineRollbackStep(state(live: nil, restored: true)),
            .blocked(.databaseNotRestored(expected: 15, found: nil))
        )
    }

    func testAMigratedDatabaseWithoutItsBackupBlocksTheRollback() {
        let missing = EngineRollbackState(
            databaseBefore: 15, liveDatabase: 16, backupPresent: false,
            databaseRestored: false, failedTreeInPlace: true, treeRestored: false
        )
        XCTAssertEqual(engineRollbackStep(missing), .blocked(.backupMissing))
    }

    func testWithoutADatabaseBeforeTheSwitchOnlyTheTreeGoesBack() {
        let noDatabase = EngineRollbackState(
            databaseBefore: nil, liveDatabase: 3, backupPresent: false,
            databaseRestored: false, failedTreeInPlace: true, treeRestored: false
        )
        XCTAssertEqual(engineRollbackStep(noDatabase), .restoreTree)
    }

    func testATreeStillInPlaceAfterItsStepBlocks() {
        XCTAssertEqual(engineRollbackStep(state(live: 15, treeRestored: true)), .blocked(.treeNotRestored))
    }

    private func state(live: Int?) -> EngineRollbackState {
        state(live: live, restored: false)
    }

    private func state(live: Int?, restored: Bool) -> EngineRollbackState {
        EngineRollbackState(
            databaseBefore: 15, liveDatabase: live, backupPresent: true,
            databaseRestored: restored, failedTreeInPlace: true, treeRestored: false
        )
    }

    private func state(live: Int?, treeInPlace: Bool) -> EngineRollbackState {
        EngineRollbackState(
            databaseBefore: 15, liveDatabase: live, backupPresent: true,
            databaseRestored: true, failedTreeInPlace: treeInPlace, treeRestored: !treeInPlace
        )
    }

    private func state(live: Int?, treeRestored: Bool) -> EngineRollbackState {
        EngineRollbackState(
            databaseBefore: 15, liveDatabase: live, backupPresent: true,
            databaseRestored: true, failedTreeInPlace: true, treeRestored: treeRestored
        )
    }
}
