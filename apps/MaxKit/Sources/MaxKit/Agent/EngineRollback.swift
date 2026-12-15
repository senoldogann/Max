import Foundation

/// What reading a store's `PRAGMA user_version` found.
public enum EngineStoreReading: Equatable, Sendable {
    case missing
    case version(Int)
    /// Present, but it could not be read (not a database, an open error, busy past the timeout).
    case unreadable
}

/// Where the engine trees are while a failed engine is rolled back.
public struct EngineRollbackTrees: Equatable, Sendable {
    /// A failed (pending) tree is at `engine` or in `engine.old`.
    public let failedTree: Bool
    /// A tree is in the start path MaxAgent executes.
    public let engineInPlace: Bool
    /// A previous tree is set aside in `engine.old`.
    public let previousAside: Bool

    public init(failedTree: Bool, engineInPlace: Bool, previousAside: Bool) {
        self.failedTree = failedTree
        self.engineInPlace = engineInPlace
        self.previousAside = previousAside
    }
}

/// The steps the current pass has already run, so a step that did not take effect blocks
/// instead of running again.
public struct EngineRollbackPass: Equatable, Sendable {
    public var withdrewFailedTree: Bool
    public var parkedPreviousTree: Bool
    public var restoredDatabase: Bool
    public var restoredPreviousTree: Bool

    public init(withdrewFailedTree: Bool, parkedPreviousTree: Bool, restoredDatabase: Bool, restoredPreviousTree: Bool) {
        self.withdrewFailedTree = withdrewFailedTree
        self.parkedPreviousTree = parkedPreviousTree
        self.restoredDatabase = restoredDatabase
        self.restoredPreviousTree = restoredPreviousTree
    }
}

/// What is on disk and in the marker while a failed engine is rolled back, read again before
/// every step.
public struct EngineRollbackState: Equatable, Sendable {
    /// The marker's database version from before the switch; nil when there was no database.
    public let databaseBefore: Int?
    public let archiveNewStore: Bool
    public let liveDatabase: EngineStoreReading
    /// The backup the marker names; `.missing` also when the marker names none.
    public let backup: EngineStoreReading
    /// The marker records a database restore that has begun.
    public let restoreBegun: Bool
    /// That restore's folder holds a replaced main file: the live store was moved out.
    public let replacedHoldsStore: Bool
    /// The live main file and log are byte for byte the backup's: nothing wrote or replaced the
    /// store since the backup moved in (no engine can start while it does).
    public let liveMatchesBackup: Bool
    /// The marker records that the restored store was verified.
    public let restoreVerified: Bool
    public let trees: EngineRollbackTrees
    public let pass: EngineRollbackPass

    public init(
        databaseBefore: Int?, liveDatabase: EngineStoreReading, backup: EngineStoreReading,
        restoreBegun: Bool, replacedHoldsStore: Bool, liveMatchesBackup: Bool, restoreVerified: Bool,
        trees: EngineRollbackTrees, pass: EngineRollbackPass, archiveNewStore: Bool = false
    ) {
        self.databaseBefore = databaseBefore
        self.archiveNewStore = archiveNewStore
        self.liveDatabase = liveDatabase
        self.backup = backup
        self.restoreBegun = restoreBegun
        self.replacedHoldsStore = replacedHoldsStore
        self.liveMatchesBackup = liveMatchesBackup
        self.restoreVerified = restoreVerified
        self.trees = trees
        self.pass = pass
    }
}

public enum EngineRollbackStep: Equatable, Sendable {
    /// Rename the failed tree out of the start path.
    case withdrawFailedTree
    /// Move a previous tree that is already in the start path aside before the database moves.
    case parkPreviousTree
    case restoreDatabase
    case archiveNewStore
    /// Write into the marker that the restored store is verified.
    case recordRestoreVerified
    /// Move the previous tree from `engine.old` into the start path.
    case restorePreviousTree
    case clearMarker
    case blocked(EngineRollbackError)
}

public enum EngineRollbackError: Error, Equatable, Sendable {
    /// There is no rolling-back marker to work from.
    case noRollback
    /// The database must go back, but the backup the marker names is missing or not one Max writes.
    case backupMissing
    /// A legacy install left a store but no verified record of what preceded it.
    case databaseOriginUnknown
    /// The backup cannot be read, or does not report the version recorded before the switch.
    case backupUnusable(expected: Int, found: Int?)
    /// The store does not report the version recorded before the switch, after a restore began;
    /// `found` is nil when it is missing or unreadable.
    case databaseNotRestored(expected: Int, found: Int?)
    /// The store reports the recorded version but is not the backup that was moved in, for
    /// example a fresh store an engine created while the live one was moved aside.
    case restoreNotVerifiable
    /// A tree step ran in this pass and the tree is still where it was.
    case treeNotMoved
    /// A previous tree is both in the start path and in `engine.old`.
    case treesConflict
    /// The marker names a replaced-database folder that is not one Max writes.
    case invalidMarker
}

/// No engine can start while the store is not in place: the failed tree leaves the start path
/// first (MaxAgent then exits at every start), the database goes back and is verified and the
/// verdict recorded, the previous tree goes back in, and the marker is cleared last. A previous
/// tree an older pass already put back is moved aside before the database moves. Every step is
/// decided from the disk and the marker, so each can be repeated after a crash anywhere.
public func engineRollbackStep(_ state: EngineRollbackState) -> EngineRollbackStep {
    if state.trees.failedTree {
        return state.pass.withdrewFailedTree ? .blocked(.treeNotMoved) : .withdrawFailedTree
    }
    let databaseStep: EngineRollbackStep? = state.archiveNewStore ? .archiveNewStore : state.databaseBefore.flatMap {
        engineDatabaseStep(state, before: $0)
    }
    if let step = databaseStep {
        let movesDatabase = step == .restoreDatabase || step == .archiveNewStore
        guard movesDatabase, state.trees.engineInPlace else { return step }
        if state.trees.previousAside { return .blocked(.treesConflict) }
        return state.pass.parkedPreviousTree ? .blocked(.treeNotMoved) : .parkPreviousTree
    }
    if !state.trees.engineInPlace, state.trees.previousAside {
        return state.pass.restoredPreviousTree ? .blocked(.treeNotMoved) : .restorePreviousTree
    }
    return .clearMarker
}

/// The database step, or nil when the database needs nothing more.
///
/// A store migrated past the recorded version, a missing one or an unreadable one is restored,
/// only from a backup at the recorded version. A restore is verified only when the store reports
/// the recorded version and is still the backup's files; once verified it is never restored
/// again and must keep the recorded version. A store below the recorded version blocks, and so
/// does any other store once a restore moved the live one out.
func engineDatabaseStep(_ state: EngineRollbackState, before: Int) -> EngineRollbackStep? {
    let atRecorded = state.liveDatabase == .version(before)
    let notRestored = EngineRollbackStep.blocked(.databaseNotRestored(expected: before, found: state.liveDatabase.version))
    if state.restoreVerified { return atRecorded ? nil : notRestored }
    let movedIn = state.replacedHoldsStore && state.liveDatabase != .missing
    if state.pass.restoredDatabase || (state.restoreBegun && (atRecorded || movedIn)) {
        guard atRecorded else { return notRestored }
        return state.liveMatchesBackup ? .recordRestoreVerified : .blocked(.restoreNotVerifiable)
    }
    if atRecorded { return nil }
    if let live = state.liveDatabase.version, live < before { return notRestored }
    switch state.backup {
    case .version(before): return .restoreDatabase
    case .missing: return .blocked(.backupMissing)
    case .version, .unreadable: return .blocked(.backupUnusable(expected: before, found: state.backup.version))
    }
}

extension EngineStoreReading {
    var version: Int? {
        if case .version(let version) = self { return version }
        return nil
    }
}

/// How a finished rollback left the data directory.
public struct EngineRollbackOutcome: Equatable, Sendable {
    /// A previous engine tree is in place; false after a failed first install was taken away.
    public let previousEngine: Bool
    /// Where this pass moved the replaced store; nil when it did not restore the database.
    public let replacedDatabase: URL?

    public init(previousEngine: Bool, replacedDatabase: URL?) {
        self.previousEngine = previousEngine
        self.replacedDatabase = replacedDatabase
    }
}

/// What the owner is told once a rollback has run.
public enum EngineRollbackVerdict: Equatable, Sendable {
    /// The previous engine is back and passed its health check.
    case rolledBack
    /// There was no previous engine; the failed first install was taken away.
    case firstInstallFailed
    /// The previous engine is back but did not pass its health check.
    case rollbackFailed
}

/// `previousEngineHealthy` is only consulted when a previous engine is in place.
public func engineRollbackVerdict(previousEngine: Bool, previousEngineHealthy: Bool) -> EngineRollbackVerdict {
    guard previousEngine else { return .firstInstallFailed }
    return previousEngineHealthy ? .rolledBack : .rollbackFailed
}
