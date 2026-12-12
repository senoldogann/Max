import XCTest
@testable import MaxKit

/// Task 347: the order and the verdicts of a resumable rollback, decided from what is on disk.
final class EngineRollbackStepTests: XCTestCase {
    private struct Case {
        let name: String
        let state: EngineRollbackState
        let step: EngineRollbackStep
    }

    func testTheStepForEachState() {
        let cases: [Case] = [
            Case(name: "the failed tree goes back first", state: state(live: .version(16)), step: .restoreTree),
            Case(name: "a tree still pending after its step", state: state(live: .version(16), treeRestored: true),
                 step: .blocked(.treeNotRestored)),
            Case(name: "a migrated store", state: state(tree: false, live: .version(16)), step: .restoreDatabase),
            Case(name: "a missing store", state: state(tree: false, live: .missing), step: .restoreDatabase),
            Case(name: "an unreadable store, good backup", state: state(tree: false, live: .unreadable), step: .restoreDatabase),
            Case(name: "an unreadable store, unreadable backup",
                 state: state(tree: false, live: .unreadable, backup: .unreadable),
                 step: .blocked(.backupUnusable(expected: 15, found: nil))),
            Case(name: "a backup at another version", state: state(tree: false, live: .version(16), backup: .version(14)),
                 step: .blocked(.backupUnusable(expected: 15, found: 14))),
            Case(name: "no backup", state: state(tree: false, live: .version(16), backup: .missing),
                 step: .blocked(.backupMissing)),
            Case(name: "a store never migrated", state: state(tree: false, live: .version(15)), step: .clearMarker),
            Case(name: "a store below the recorded version", state: state(tree: false, live: .version(14)),
                 step: .blocked(.databaseNotRestored(expected: 15, found: 14))),
            Case(name: "restored this pass, verified", state: state(live: .version(15), progress: .thisPass),
                 step: .recordRestoreVerified),
            Case(name: "restored this pass, not verified", state: state(live: .version(14), progress: .thisPass),
                 step: .blocked(.databaseNotRestored(expected: 15, found: 14))),
            Case(name: "restored this pass, unreadable", state: state(live: .unreadable, progress: .thisPass),
                 step: .blocked(.databaseNotRestored(expected: 15, found: nil))),
            Case(name: "a begun restore at the recorded version", state: state(live: .version(15), progress: .movedIn),
                 step: .recordRestoreVerified),
            Case(name: "a moved-in restore above the recorded version", state: state(live: .version(17), progress: .movedIn),
                 step: .blocked(.databaseNotRestored(expected: 15, found: 17))),
            Case(name: "a moved-in restore, unreadable", state: state(live: .unreadable, progress: .movedIn),
                 step: .blocked(.databaseNotRestored(expected: 15, found: nil))),
            Case(name: "a begun restore cut off before the main file moved", state: state(live: .version(16), progress: .begun),
                 step: .restoreDatabase),
            Case(name: "a begun restore cut off with the store missing", state: state(live: .missing, progress: .movedIn),
                 step: .restoreDatabase),
            Case(name: "a verified restore", state: state(live: .version(15), progress: .verified), step: .clearMarker),
            Case(name: "a verified restore that moved again", state: state(live: .version(16), progress: .verified),
                 step: .blocked(.databaseNotRestored(expected: 15, found: 16))),
            Case(name: "a verified restore, store missing", state: state(live: .missing, progress: .verified),
                 step: .blocked(.databaseNotRestored(expected: 15, found: nil))),
        ]
        for testCase in cases {
            XCTAssertEqual(engineRollbackStep(testCase.state), testCase.step, testCase.name)
        }
    }

    func testWithoutADatabaseBeforeTheSwitchOnlyTheTreeGoesBack() {
        let noDatabase = EngineRollbackState(
            databaseBefore: nil, liveDatabase: .version(3), backup: .missing, restoreBegun: false,
            replacedHoldsStore: false, restoreVerified: false, restoredThisPass: false,
            failedTreeInPlace: true, treeRestored: false
        )
        XCTAssertEqual(engineRollbackStep(noDatabase), .restoreTree)
        let treeBack = EngineRollbackState(
            databaseBefore: nil, liveDatabase: .version(3), backup: .missing, restoreBegun: false,
            replacedHoldsStore: false, restoreVerified: false, restoredThisPass: false,
            failedTreeInPlace: false, treeRestored: true
        )
        XCTAssertEqual(engineRollbackStep(treeBack), .clearMarker)
    }

    /// Moved out of `EngineInstaller.swift`: the marker a failed verdict writes.
    func testTheRollbackMarkerForEachRecord() {
        let recorded = EngineInstallMarker(build: "2", databaseVersion: 15, databaseBackup: "maxd-1.sqlite3", rollingBack: false)
        let noBackup = EngineInstallMarker(build: "2", databaseVersion: 15)
        let begun = recorded.beginningRollback(backup: "maxd-1.sqlite3").restoringDatabase(into: "database-replaced-x")
        let cases: [(String, EngineInstallMarker?, String?, EngineInstallMarker)] = [
            ("the recorded marker of the failed build", recorded, "maxd-receipt.sqlite3",
             recorded.beginningRollback(backup: "maxd-1.sqlite3")),
            ("no backup in the marker: the receipt's", noBackup, "maxd-receipt.sqlite3",
             noBackup.beginningRollback(backup: "maxd-receipt.sqlite3")),
            ("a marker for another build: nothing known about the database", EngineInstallMarker(build: "3", databaseVersion: 15),
             "maxd-receipt.sqlite3", EngineInstallMarker(build: "2", databaseVersion: nil).beginningRollback(backup: "maxd-receipt.sqlite3")),
            ("no marker and no receipt", nil, nil, EngineInstallMarker(build: "2", databaseVersion: nil).beginningRollback(backup: nil)),
            ("recorded progress is kept", begun, nil, begun),
        ]
        for (name, marker, receipt, expected) in cases {
            let built = engineRollbackMarker(recorded: marker, failedBuild: "2", receiptBackup: receipt)
            XCTAssertEqual(built, expected, name)
            XCTAssertTrue(built.rollingBack, name)
        }
    }

    /// Moved out of `EngineInstaller.swift`: what the owner is told after a rollback.
    func testTheVerdictForEachOutcome() {
        let cases: [(Bool, Bool, EngineRollbackVerdict)] = [
            (true, true, .rolledBack),
            (true, false, .rollbackFailed),
            (false, true, .firstInstallFailed),
            (false, false, .firstInstallFailed),
        ]
        for (previous, healthy, verdict) in cases {
            XCTAssertEqual(
                engineRollbackVerdict(previousEngine: previous, previousEngineHealthy: healthy), verdict,
                "previous \(previous), healthy \(healthy)"
            )
        }
    }

    private enum Progress {
        case none, begun, movedIn, thisPass, verified
    }

    private func state(live: EngineStoreReading) -> EngineRollbackState {
        build(tree: true, treeRestored: false, live: live, backup: .version(15), progress: .none)
    }

    private func state(live: EngineStoreReading, treeRestored: Bool) -> EngineRollbackState {
        build(tree: true, treeRestored: treeRestored, live: live, backup: .version(15), progress: .none)
    }

    private func state(tree: Bool, live: EngineStoreReading) -> EngineRollbackState {
        build(tree: tree, treeRestored: false, live: live, backup: .version(15), progress: .none)
    }

    private func state(tree: Bool, live: EngineStoreReading, backup: EngineStoreReading) -> EngineRollbackState {
        build(tree: tree, treeRestored: false, live: live, backup: backup, progress: .none)
    }

    private func state(live: EngineStoreReading, progress: Progress) -> EngineRollbackState {
        build(tree: false, treeRestored: true, live: live, backup: .version(15), progress: progress)
    }

    private func build(
        tree: Bool, treeRestored: Bool, live: EngineStoreReading, backup: EngineStoreReading, progress: Progress
    ) -> EngineRollbackState {
        EngineRollbackState(
            databaseBefore: 15, liveDatabase: live, backup: backup,
            restoreBegun: progress != .none, replacedHoldsStore: progress == .movedIn || progress == .thisPass,
            restoreVerified: progress == .verified, restoredThisPass: progress == .thisPass,
            failedTreeInPlace: tree, treeRestored: treeRestored
        )
    }
}
