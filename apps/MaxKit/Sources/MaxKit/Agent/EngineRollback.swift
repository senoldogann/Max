import Foundation

/// What is on disk while a failed engine is rolled back, read again before every step.
public struct EngineRollbackState: Equatable, Sendable {
    /// The marker's database version from before the switch; nil when there was no database.
    public let databaseBefore: Int?
    /// The live store's `PRAGMA user_version`; nil when the store is missing.
    public let liveDatabase: Int?
    /// The backup the marker names exists.
    public let backupPresent: Bool
    /// This pass already put the backup back, so the live version is now the verdict on it.
    public let databaseRestored: Bool
    /// The failed tree (the pending one) is still at `engine`.
    public let failedTreeInPlace: Bool
    /// This pass already put the previous tree back, or took the failed first install away.
    public let treeRestored: Bool

    public init(
        databaseBefore: Int?, liveDatabase: Int?, backupPresent: Bool,
        databaseRestored: Bool, failedTreeInPlace: Bool, treeRestored: Bool
    ) {
        self.databaseBefore = databaseBefore
        self.liveDatabase = liveDatabase
        self.backupPresent = backupPresent
        self.databaseRestored = databaseRestored
        self.failedTreeInPlace = failedTreeInPlace
        self.treeRestored = treeRestored
    }
}

public enum EngineRollbackStep: Equatable, Sendable {
    case restoreDatabase
    case restoreTree
    case clearMarker
    case blocked(EngineRollbackError)
}

public enum EngineRollbackError: Error, Equatable, Sendable {
    /// There is no rolling-back marker to work from.
    case noRollback
    /// The database must go back, but the backup the marker names is missing or not one Max writes.
    case backupMissing
    /// The restored store does not report the version recorded before the switch.
    case databaseNotRestored(expected: Int, found: Int?)
    /// The failed tree is still in place after it was rolled back.
    case treeNotRestored
}

/// The database goes back first and is verified before the tree moves: a previous engine never
/// meets a database it would refuse, and with no previous tree at all the database still goes
/// back. The marker is cleared last, so every step before it can be repeated from what is on disk.
///
/// A store migrated past the recorded version, or a missing one (a restore cut off after the live
/// store moved aside), is restored. Once restored, it must report exactly the recorded version.
public func engineRollbackStep(_ state: EngineRollbackState) -> EngineRollbackStep {
    if let before = state.databaseBefore {
        if state.databaseRestored {
            if state.liveDatabase != before {
                return .blocked(.databaseNotRestored(expected: before, found: state.liveDatabase))
            }
        } else if state.liveDatabase.map({ $0 > before }) ?? true {
            return state.backupPresent ? .restoreDatabase : .blocked(.backupMissing)
        }
    }
    if state.failedTreeInPlace {
        return state.treeRestored ? .blocked(.treeNotRestored) : .restoreTree
    }
    return .clearMarker
}

/// How a finished rollback left the data directory.
public struct EngineRollbackOutcome: Equatable, Sendable {
    /// A previous engine tree is in place; false after a failed first install was taken away.
    public let previousEngine: Bool
    /// Where this pass moved the migrated store; nil when it did not restore the database.
    public let replacedDatabase: URL?

    public init(previousEngine: Bool, replacedDatabase: URL?) {
        self.previousEngine = previousEngine
        self.replacedDatabase = replacedDatabase
    }
}

#if os(macOS)
/// Runs the rollback a rolling-back marker describes, only while MaxAgent cannot start maxd.
/// Every pass starts from what is on disk, so a pass cut off at any point is finished by the next
/// one, and a finished pass leaves nothing to do. A step that fails throws and leaves the marker
/// and the backup in place.
public struct EngineRollback: Sendable {
    private let layout: EngineInstallLayout

    public init(layout: EngineInstallLayout) {
        self.layout = layout
    }

    public func run(now: Date) throws -> EngineRollbackOutcome {
        guard let marker = layout.installMarker, marker.rollingBack else { throw EngineRollbackError.noRollback }
        let backup = try backupURL(marker)
        var databaseRestored = false
        var treeRestored = false
        var replaced: URL?
        while true {
            let state = EngineRollbackState(
                databaseBefore: marker.databaseVersion,
                liveDatabase: try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: layout.root)),
                backupPresent: backup.map { FileManager.default.fileExists(atPath: $0.path) } ?? false,
                databaseRestored: databaseRestored,
                failedTreeInPlace: layout.isPending,
                treeRestored: treeRestored
            )
            switch engineRollbackStep(state) {
            case .restoreDatabase:
                guard let backup else { throw EngineRollbackError.backupMissing }
                replaced = try EngineDatabaseRestore(root: layout.root).restore(backup: backup, now: now)
                databaseRestored = true
            case .restoreTree:
                _ = try layout.rollback()
                treeRestored = true
            case .clearMarker:
                try layout.clearInstallMarker()
                return EngineRollbackOutcome(
                    previousEngine: FileManager.default.fileExists(atPath: layout.engine.path),
                    replacedDatabase: replaced
                )
            case .blocked(let error):
                throw error
            }
        }
    }

    /// A name the marker records that is not one the updater writes is never followed.
    private func backupURL(_ marker: EngineInstallMarker) throws -> URL? {
        guard let name = marker.databaseBackup else { return nil }
        guard let url = layout.databaseBackup(named: name) else { throw EngineRollbackError.backupMissing }
        return url
    }
}
#endif
