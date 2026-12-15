import XCTest
@testable import MaxKit

/// Task 347: the order and the verdicts of a resumable rollback, decided from what is on disk.
final class EngineRollbackStepTests: XCTestCase {
    private struct Case {
        let name: String
        let state: EngineRollbackState
        let step: EngineRollbackStep
    }

    /// Where the trees are: the failed one at `engine`, none in the start path with the previous
    /// one aside, the previous one in the start path, or no tree at all (a first install).
    private enum Trees {
        case failedInPlace, previousAside, previousInPlace, previousInPlaceFailedAside, none
    }

    /// The database progress the marker records and what the restore left on disk.
    private enum Progress {
        case none, begun, movedIn, movedInChanged, thisPass, verified, verifiedChanged
    }

    func testTheTreeStepsAndTheRestoreGate() {
        let cases: [Case] = [
            Case(name: "the failed tree leaves first", state: state(.failedInPlace, live: .version(16)), step: .withdrawFailedTree),
            Case(name: "the failed tree is still there after its step",
                 state: state(.failedInPlace, live: .version(16), pass: pass(withdrew: true)), step: .blocked(.treeNotMoved)),
            Case(name: "a failed tree swapped into the backup", state: state(.previousInPlaceFailedAside, live: .version(16)),
                 step: .withdrawFailedTree),
            Case(name: "no engine, a migrated store", state: state(.previousAside, live: .version(16)), step: .restoreDatabase),
            Case(name: "a first install, a migrated store", state: state(.none, live: .version(16)), step: .restoreDatabase),
            Case(name: "the previous engine in place, a migrated store", state: state(.previousInPlace, live: .version(16)),
                 step: .parkPreviousTree),
            Case(name: "the previous engine still in place after parking",
                 state: state(.previousInPlace, live: .version(16), pass: pass(parked: true)), step: .blocked(.treeNotMoved)),
            Case(name: "no engine, a missing store", state: state(.previousAside, live: .missing), step: .restoreDatabase),
            Case(name: "no engine, an unreadable store", state: state(.previousAside, live: .unreadable), step: .restoreDatabase),
            Case(name: "an unreadable store and backup", state: state(.previousAside, live: .unreadable, backup: .unreadable),
                 step: .blocked(.backupUnusable(expected: 15, found: nil))),
            Case(name: "a backup at another version", state: state(.previousAside, live: .version(16), backup: .version(14)),
                 step: .blocked(.backupUnusable(expected: 15, found: 14))),
            Case(name: "no backup", state: state(.previousAside, live: .version(16), backup: .missing),
                 step: .blocked(.backupMissing)),
        ]
        check(cases)
    }

    func testTheDatabaseStepAndTheLastSteps() {
        let notRestored: (Int?) -> EngineRollbackStep = { .blocked(.databaseNotRestored(expected: 15, found: $0)) }
        let cases: [Case] = [
            Case(name: "a store never migrated: the previous tree comes back", state: state(.previousAside, live: .version(15)),
                 step: .restorePreviousTree),
            Case(name: "a store never migrated, previous engine in place", state: state(.previousInPlace, live: .version(15)),
                 step: .clearMarker),
            Case(name: "a store below the recorded version", state: state(.previousAside, live: .version(14)), step: notRestored(14)),
            Case(name: "restored this pass", state: state(.previousAside, live: .version(15), progress: .thisPass),
                 step: .recordRestoreVerified),
            Case(name: "restored this pass, another version", state: state(.previousAside, live: .version(14), progress: .thisPass),
                 step: notRestored(14)),
            Case(name: "restored this pass, unreadable", state: state(.previousAside, live: .unreadable, progress: .thisPass),
                 step: notRestored(nil)),
            Case(name: "moved in, cut off before the verdict", state: state(.previousAside, live: .version(15), progress: .movedIn),
                 step: .recordRestoreVerified),
            Case(name: "moved in, then replaced by a fresh store at the recorded version",
                 state: state(.previousInPlace, live: .version(15), progress: .movedInChanged), step: .blocked(.restoreNotVerifiable)),
            Case(name: "moved in, above the recorded version", state: state(.previousAside, live: .version(17), progress: .movedIn),
                 step: notRestored(17)),
            Case(name: "moved in, unreadable", state: state(.previousAside, live: .unreadable, progress: .movedIn),
                 step: notRestored(nil)),
            Case(name: "begun, cut off before the main file moved", state: state(.previousAside, live: .version(16), progress: .begun),
                 step: .restoreDatabase),
            Case(name: "moved out, cut off before the backup moved in", state: state(.previousAside, live: .missing, progress: .movedIn),
                 step: .restoreDatabase),
            Case(name: "verified, no tree in place", state: state(.previousAside, live: .version(15), progress: .verified),
                 step: .restorePreviousTree),
            Case(name: "verified, the previous tree still aside after its step",
                 state: state(.previousAside, live: .version(15), progress: .verified, pass: pass(restoredPrevious: true)),
                 step: .blocked(.treeNotMoved)),
            Case(name: "verified, the previous engine running on it",
                 state: state(.previousInPlace, live: .version(15), progress: .verifiedChanged), step: .clearMarker),
            Case(name: "verified, a first install", state: state(.none, live: .version(15), progress: .verified), step: .clearMarker),
            Case(name: "verified, then moved again", state: state(.previousInPlace, live: .version(16), progress: .verified),
                 step: notRestored(16)),
            Case(name: "verified, store missing", state: state(.previousAside, live: .missing, progress: .verified),
                 step: notRestored(nil)),
        ]
        check(cases)
    }

    private func check(_ cases: [Case]) {
        for testCase in cases {
            XCTAssertEqual(engineRollbackStep(testCase.state), testCase.step, testCase.name)
        }
    }

    func testWithoutADatabaseBeforeTheSwitchOnlyTheTreesMove() {
        XCTAssertEqual(engineRollbackStep(state(.failedInPlace, live: .version(3), before: nil)), .withdrawFailedTree)
        XCTAssertEqual(engineRollbackStep(state(.previousAside, live: .version(3), before: nil)), .restorePreviousTree)
        XCTAssertEqual(engineRollbackStep(state(.none, live: .version(3), before: nil)), .clearMarker)
    }

    func testABothTreesInPlaceConflictBlocksTheRestore() {
        let both = EngineRollbackState(
            databaseBefore: 15, liveDatabase: .version(16), backup: .version(15), restoreBegun: false,
            replacedHoldsStore: false, liveMatchesBackup: false, restoreVerified: false,
            trees: EngineRollbackTrees(failedTree: false, engineInPlace: true, previousAside: true), pass: pass()
        )
        XCTAssertEqual(engineRollbackStep(both), .blocked(.treesConflict))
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

    private func pass() -> EngineRollbackPass {
        EngineRollbackPass(withdrewFailedTree: false, parkedPreviousTree: false, restoredDatabase: false, restoredPreviousTree: false)
    }

    private func pass(withdrew: Bool) -> EngineRollbackPass {
        EngineRollbackPass(withdrewFailedTree: withdrew, parkedPreviousTree: false, restoredDatabase: false, restoredPreviousTree: false)
    }

    private func pass(parked: Bool) -> EngineRollbackPass {
        EngineRollbackPass(withdrewFailedTree: false, parkedPreviousTree: parked, restoredDatabase: false, restoredPreviousTree: false)
    }

    private func pass(restoredPrevious: Bool) -> EngineRollbackPass {
        EngineRollbackPass(
            withdrewFailedTree: false, parkedPreviousTree: false, restoredDatabase: false, restoredPreviousTree: restoredPrevious
        )
    }

    private func state(_ trees: Trees, live: EngineStoreReading) -> EngineRollbackState {
        build(trees, live: live, backup: .version(15), progress: .none, pass: pass(), before: 15)
    }

    private func state(_ trees: Trees, live: EngineStoreReading, before: Int?) -> EngineRollbackState {
        build(trees, live: live, backup: .version(15), progress: .none, pass: pass(), before: before)
    }

    private func state(_ trees: Trees, live: EngineStoreReading, pass: EngineRollbackPass) -> EngineRollbackState {
        build(trees, live: live, backup: .version(15), progress: .none, pass: pass, before: 15)
    }

    private func state(_ trees: Trees, live: EngineStoreReading, backup: EngineStoreReading) -> EngineRollbackState {
        build(trees, live: live, backup: backup, progress: .none, pass: pass(), before: 15)
    }

    private func state(_ trees: Trees, live: EngineStoreReading, progress: Progress) -> EngineRollbackState {
        build(trees, live: live, backup: .version(15), progress: progress, pass: pass(restoredDatabase: progress == .thisPass), before: 15)
    }

    private func state(
        _ trees: Trees, live: EngineStoreReading, progress: Progress, pass: EngineRollbackPass
    ) -> EngineRollbackState {
        build(trees, live: live, backup: .version(15), progress: progress, pass: pass, before: 15)
    }

    private func pass(restoredDatabase: Bool) -> EngineRollbackPass {
        EngineRollbackPass(withdrewFailedTree: false, parkedPreviousTree: false, restoredDatabase: restoredDatabase, restoredPreviousTree: false)
    }

    private func build(
        _ trees: Trees, live: EngineStoreReading, backup: EngineStoreReading, progress: Progress,
        pass: EngineRollbackPass, before: Int?
    ) -> EngineRollbackState {
        let verified = progress == .verified || progress == .verifiedChanged
        return EngineRollbackState(
            databaseBefore: before, liveDatabase: live, backup: backup,
            restoreBegun: progress != .none, replacedHoldsStore: progress != .none && progress != .begun,
            liveMatchesBackup: progress == .movedIn || progress == .thisPass || progress == .verified,
            restoreVerified: verified, trees: treeState(trees), pass: pass
        )
    }

    private func treeState(_ trees: Trees) -> EngineRollbackTrees {
        switch trees {
        case .failedInPlace: EngineRollbackTrees(failedTree: true, engineInPlace: true, previousAside: true)
        case .previousAside: EngineRollbackTrees(failedTree: false, engineInPlace: false, previousAside: true)
        case .previousInPlace: EngineRollbackTrees(failedTree: false, engineInPlace: true, previousAside: false)
        case .previousInPlaceFailedAside: EngineRollbackTrees(failedTree: true, engineInPlace: true, previousAside: false)
        case .none: EngineRollbackTrees(failedTree: false, engineInPlace: false, previousAside: false)
        }
    }
}
