import Foundation

/// What reading a store's `PRAGMA user_version` found.
public enum EngineStoreReading: Equatable, Sendable {
    case missing
    case version(Int)
    /// Present, but it could not be read (not a database, an open error, busy past the timeout).
    case unreadable
}

/// What is on disk while a failed engine is rolled back, read again before every step.
public struct EngineRollbackState: Equatable, Sendable {
    /// The marker's database version from before the switch; nil when there was no database.
    public let databaseBefore: Int?
    public let liveDatabase: EngineStoreReading
    /// The backup the marker names; `.missing` also when the marker names none.
    public let backup: EngineStoreReading
    /// The marker records a database restore that has begun.
    public let restoreBegun: Bool
    /// That restore's folder holds a replaced main file: the live store was moved out, and a
    /// live store present now was moved in from the backup.
    public let replacedHoldsStore: Bool
    /// The marker records that the restored store reported `databaseBefore`.
    public let restoreVerified: Bool
    /// This pass put the backup back, so the live version is now the verdict on it.
    public let restoredThisPass: Bool
    /// The failed tree (the pending one) is still at `engine`.
    public let failedTreeInPlace: Bool
    /// This pass already put the previous tree back, or took the failed first install away.
    public let treeRestored: Bool

    public init(
        databaseBefore: Int?, liveDatabase: EngineStoreReading, backup: EngineStoreReading,
        restoreBegun: Bool, replacedHoldsStore: Bool, restoreVerified: Bool, restoredThisPass: Bool,
        failedTreeInPlace: Bool, treeRestored: Bool
    ) {
        self.databaseBefore = databaseBefore
        self.liveDatabase = liveDatabase
        self.backup = backup
        self.restoreBegun = restoreBegun
        self.replacedHoldsStore = replacedHoldsStore
        self.restoreVerified = restoreVerified
        self.restoredThisPass = restoredThisPass
        self.failedTreeInPlace = failedTreeInPlace
        self.treeRestored = treeRestored
    }
}

public enum EngineRollbackStep: Equatable, Sendable {
    case restoreTree
    case restoreDatabase
    /// Write into the marker that the restored store reported the recorded version.
    case recordRestoreVerified
    case clearMarker
    case blocked(EngineRollbackError)
}

public enum EngineRollbackError: Error, Equatable, Sendable {
    /// There is no rolling-back marker to work from.
    case noRollback
    /// The database must go back, but the backup the marker names is missing or not one Max writes.
    case backupMissing
    /// The backup cannot be read, or does not report the version recorded before the switch.
    case backupUnusable(expected: Int, found: Int?)
    /// The store does not report the version recorded before the switch, after a restore began;
    /// `found` is nil when it is missing or unreadable.
    case databaseNotRestored(expected: Int, found: Int?)
    /// The failed tree is still in place after it was rolled back.
    case treeNotRestored
    /// The marker names a replaced-database folder that is not one Max writes.
    case invalidMarker
}

/// The tree goes back first: the failed engine never runs again, so it can never migrate the
/// restored store. Until the database is back, the previous engine refuses the migrated store at
/// every start and writes nothing, and with no tree at all MaxAgent cannot start maxd. Then the
/// database goes back, is verified and the verdict recorded, and the marker is cleared last, so
/// every step before it can be repeated from what is on disk and the marker.
///
/// A store migrated past the recorded version, a missing one (a restore cut off after the live
/// store moved aside) or an unreadable one is restored, only from a backup at the recorded
/// version. A store below the recorded version blocks, and so does any store other than the
/// recorded version once a restore moved the backup in; once the restore is verified, the store is
/// never restored again and must still report the recorded version.
public func engineRollbackStep(_ state: EngineRollbackState) -> EngineRollbackStep {
    if state.failedTreeInPlace {
        return state.treeRestored ? .blocked(.treeNotRestored) : .restoreTree
    }
    guard let before = state.databaseBefore else { return .clearMarker }
    let atRecorded = state.liveDatabase == .version(before)
    let notRestored = EngineRollbackStep.blocked(.databaseNotRestored(expected: before, found: state.liveDatabase.version))
    if state.restoreVerified { return atRecorded ? .clearMarker : notRestored }
    if state.restoredThisPass { return atRecorded ? .recordRestoreVerified : notRestored }
    if atRecorded { return state.restoreBegun ? .recordRestoreVerified : .clearMarker }
    // A restore that moved its backup in and then did not verify is never run again.
    if state.restoreBegun, state.replacedHoldsStore, state.liveDatabase != .missing { return notRestored }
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
