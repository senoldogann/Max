#if os(macOS)
import Foundation

/// Runs the rollback a rolling-back marker describes. Every pass starts from what is on disk and
/// the marker's recorded progress, so a pass cut off at any point is finished by the next one, and
/// a finished pass leaves nothing to do. A step that fails throws and leaves the marker and the
/// backup in place.
public struct EngineRollback: Sendable {
    private static let noStepsYet = EngineRollbackPass(
        withdrewFailedTree: false, parkedPreviousTree: false, restoredDatabase: false, restoredPreviousTree: false
    )

    private let layout: EngineInstallLayout

    public init(layout: EngineInstallLayout) {
        self.layout = layout
    }

    /// Clears a settled marker only when the data directory is idle. Nil when a rollback step remains.
    public func settle(log: (String) -> Void) throws -> EngineRollbackOutcome? {
        try layout.withDataDirectoryLock { try settleLocked(log: log) }
    }

    private func settleLocked(log: (String) -> Void) throws -> EngineRollbackOutcome? {
        let marker = try rollingBackMarker()
        let state = try state(marker, backup: try backupURL(marker), pass: Self.noStepsYet, log: log)
        guard engineRollbackStep(state) == .clearMarker else { return nil }
        try layout.clearInstallMarker()
        return EngineRollbackOutcome(previousEngine: layout.hasEngineTree, replacedDatabase: nil)
    }

    /// Runs only while MaxAgent cannot start maxd (the caller holds the gate and the running lock).
    /// `log` receives a line for a restore and for every read error the decision treats as a state.
    public func run(now: Date, log: (String) -> Void) throws -> EngineRollbackOutcome {
        try run(now: now, beforeRollback: {}, log: log)
    }

    /// The caller can record the initial verdict under the same lease as every rollback step.
    public func run(
        now: Date, beforeRollback: () throws -> Void, log: (String) -> Void
    ) throws -> EngineRollbackOutcome {
        try layout.withDataDirectoryLock {
            try beforeRollback()
            return try runLocked(now: now, log: log)
        }
    }

    private func runLocked(now: Date, log: (String) -> Void) throws -> EngineRollbackOutcome {
        var marker = try rollingBackMarker()
        let backup = try backupURL(marker)
        var pass = Self.noStepsYet
        while true {
            switch engineRollbackStep(try state(marker, backup: backup, pass: pass, log: log)) {
            case .withdrawFailedTree:
                try layout.withdrawFailedTreeLocked()
                pass.withdrewFailedTree = true
            case .parkPreviousTree:
                try layout.parkPreviousTreeLocked()
                pass.parkedPreviousTree = true
            case .restoreDatabase:
                guard let backup else { throw EngineRollbackError.backupMissing }
                marker = try beginRestore(marker, now: now)
                let replaced = try replacedFolder(marker)
                try EngineDatabaseRestore(root: layout.root).restore(backup: backup, into: replaced, log: log)
                log("Restored the database backup \(backup.lastPathComponent); the replaced database is in \(replaced.lastPathComponent).")
                pass.restoredDatabase = true
            case .recordRestoreVerified:
                marker = marker.databaseRestoreVerified()
                try layout.writeInstallMarker(marker)
            case .restorePreviousTree:
                try layout.restorePreviousTreeLocked()
                pass.restoredPreviousTree = true
            case .clearMarker:
                try layout.clearInstallMarker()
                return EngineRollbackOutcome(
                    previousEngine: layout.hasEngineTree,
                    replacedDatabase: pass.restoredDatabase ? try replacedFolder(marker) : nil
                )
            case .blocked(let error):
                throw error
            }
        }
    }

    private func rollingBackMarker() throws -> EngineInstallMarker {
        guard let marker = try layout.readInstallMarker(), marker.rollingBack else { throw EngineRollbackError.noRollback }
        return marker
    }

    private func state(
        _ marker: EngineInstallMarker, backup: URL?, pass: EngineRollbackPass, log: (String) -> Void
    ) throws -> EngineRollbackState {
        let unverifiedRestore = marker.databaseReplaced != nil && !marker.databaseRestored
        return EngineRollbackState(
            databaseBefore: marker.databaseVersion,
            liveDatabase: read(EngineDatabaseSchema.store(in: layout.root), role: "live database", log: log),
            backup: backup.map { read($0, role: "database backup", log: log) } ?? .missing,
            restoreBegun: marker.databaseReplaced != nil, replacedHoldsStore: try replacedHoldsStore(marker),
            liveMatchesBackup: (unverifiedRestore || pass.restoredDatabase) && liveMatches(backup),
            restoreVerified: marker.databaseRestored,
            trees: EngineRollbackTrees(
                failedTree: layout.hasFailedTree, engineInPlace: layout.hasEngineTree,
                previousAside: layout.hasPreviousTreeAside
            ),
            pass: pass
        )
    }

    /// Records the replaced-database folder before the first file moves; a resumed restore
    /// reuses the recorded one.
    private func beginRestore(_ marker: EngineInstallMarker, now: Date) throws -> EngineInstallMarker {
        if marker.databaseReplaced != nil { return marker }
        let name = "database-replaced-" + EngineDatabaseRestore.stamp(now)
        guard !FileManager.default.fileExists(atPath: layout.root.appendingPathComponent(name).path) else {
            throw CocoaError(.fileWriteFileExists, userInfo: [NSFilePathErrorKey: name])
        }
        let restoring = marker.restoringDatabase(into: name)
        try layout.writeInstallMarker(restoring)
        return restoring
    }

    private func replacedHoldsStore(_ marker: EngineInstallMarker) throws -> Bool {
        guard marker.databaseReplaced != nil else { return false }
        let store = try replacedFolder(marker).appendingPathComponent(EngineDatabaseSchema.storeName)
        return FileManager.default.fileExists(atPath: store.path)
    }

    private func replacedFolder(_ marker: EngineInstallMarker) throws -> URL {
        guard let name = marker.databaseReplaced, name.hasPrefix("database-replaced-"), !name.contains("/") else {
            throw EngineRollbackError.invalidMarker
        }
        return layout.root.appendingPathComponent(name)
    }

    /// The live main file and log against the backup's. The `-shm` index is not compared: a
    /// read-only SQLite connection may rewrite it, and it holds no data.
    private func liveMatches(_ backup: URL?) -> Bool {
        guard let backup else { return false }
        let live = EngineDatabaseSchema.store(in: layout.root).path
        let files = FileManager.default
        return ["", "-wal"].allSatisfy { suffix in
            let present = files.fileExists(atPath: live + suffix)
            guard present == files.fileExists(atPath: backup.path + suffix) else { return false }
            return !present || files.contentsEqual(atPath: live + suffix, andPath: backup.path + suffix)
        }
    }

    /// A read error is a state the decision weighs (an unreadable live store is restored from a
    /// good backup), never a reason to stop before the backup could go back.
    private func read(_ store: URL, role: String, log: (String) -> Void) -> EngineStoreReading {
        do {
            return try EngineDatabaseSchema.read(database: store).map(EngineStoreReading.version) ?? .missing
        } catch {
            log("Rollback could not read the \(role) \(store.lastPathComponent): \(error).")
            return .unreadable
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
