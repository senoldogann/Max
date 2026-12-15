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

    /// The app begins fresh and legacy rollback under the launcher gate and the same data lease.
    public func run(starting failedBuild: String?, now: Date, log: (String) -> Void) throws -> EngineRollbackOutcome {
        try layout.withDataDirectoryLock {
            let marker = try plannedMarker(starting: failedBuild)
            if let failedBuild {
                do {
                    try layout.recordFailedBuild(failedBuild)
                } catch {
                    log("Could not save failed-build receipt (\(error)).")
                }
            }
            if marker != (try layout.readInstallMarker()) {
                try layout.writeInstallMarker(marker)
                log("Recorded the rollback before changing the engine or database.")
            }
            return try runLocked(now: now, log: log)
        }
    }

    /// The path displayed for either a fresh verdict or a persisted rollback uses the same plan.
    /// No missing or symlinked backup is offered to the owner.
    public func existingBackup(starting failedBuild: String?) -> URL? {
        guard let marker = try? plannedMarker(starting: failedBuild),
              let url = try? backupURL(marker),
              let info = try? url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]),
              info.isRegularFile == true, info.isSymbolicLink == false else { return nil }
        return url
    }

    private func plannedMarker(starting failedBuild: String?) throws -> EngineInstallMarker {
        let marker = try layout.readInstallMarker()
        if let failedBuild {
            return engineRollbackMarker(recorded: marker, failedBuild: failedBuild, receiptBackup: layout.databaseBackupName)
        }
        guard let marker else { throw EngineRollbackError.noRollback }
        if marker.rollingBack { return marker }
        let plan = engineResumePlan(
            marker: marker, installedBuild: layout.build, treePending: layout.isPending, failedBuild: layout.failedBuild
        )
        guard plan.finishRollback else { throw EngineRollbackError.noRollback }
        // An older interrupted rollback may have lost the receipt. The previous build's
        // predicted filename is not provenance: it may belong to another update.
        let name = layout.legacyDatabaseBackupName(for: marker.build)
        return engineRollbackMarker(recorded: marker, failedBuild: marker.build, receiptBackup: name)
    }

    private func runLocked(now: Date, log: (String) -> Void) throws -> EngineRollbackOutcome {
        var marker = try rollingBackMarker()
        let store = EngineDatabaseRestore(root: layout.root)
        var pass = Self.noStepsYet
        var retired: Set<URL> = []
        if layout.hasFailedTree {
            retired.formUnion(try layout.withdrawFailedTreeLocked(now: now))
            pass.withdrewFailedTree = true
        }
        let backup = try backupURL(marker)
        marker = try prepareDatabase(marker, backup: backup, store: store, log: log)
        while true {
            switch engineRollbackStep(try state(marker, backup: backup, pass: pass, log: log)) {
            case .withdrawFailedTree:
                retired.formUnion(try layout.withdrawFailedTreeLocked(now: now))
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
            case .archiveNewStore:
                marker = try beginRestore(marker, now: now)
                let replaced = try replacedFolder(marker)
                try store.preserveLiveFiles(into: replaced)
                marker = try recordDatabaseVerified(marker)
                log("Preserved the new database in \(replaced.lastPathComponent).")
                pass.restoredDatabase = true
            case .recordRestoreVerified:
                marker = try recordDatabaseVerified(marker)
            case .restorePreviousTree:
                try layout.restorePreviousTreeLocked()
                pass.restoredPreviousTree = true
            case .clearMarker:
                return try finish(marker, pass: pass, now: now, retired: retired, log: log)
            case .blocked(let error):
                if error == .backupMissing {
                    if marker.databaseBackup == nil {
                        log("No recorded backup receipt identifies a safe file to restore. Keep the recovery folder; do not guess a backup name.")
                    }
                    if layout.hasEngineTree && !layout.hasPreviousTreeAside {
                        try layout.parkPreviousTreeLocked()
                    }
                }
                throw error
            }
        }
    }

    private func prepareDatabase(
        _ marker: EngineInstallMarker, backup: URL?, store: EngineDatabaseRestore, log: (String) -> Void
    ) throws -> EngineInstallMarker {
        if marker.databaseWasAbsent {
            return try finishAbsentDatabaseStep(marker, store: store, log: log)
        }
        guard marker.databaseVersion == nil else { return marker }
        do {
            return try resolveUnknownOrigin(marker, backup: backup, store: store, log: log)
        } catch {
            if layout.hasEngineTree && !layout.hasPreviousTreeAside {
                try layout.parkPreviousTreeLocked()
            }
            throw error
        }
    }

    private func finishAbsentDatabaseStep(
        _ marker: EngineInstallMarker, store: EngineDatabaseRestore, log: (String) -> Void
    ) throws -> EngineInstallMarker {
        guard !marker.databaseRestored else { return marker }
        let previousIsBack = layout.build.map { $0 != marker.build } == true
            && !layout.hasPreviousTreeAside && !layout.hasFailedTree
        guard !store.hasLiveFiles || previousIsBack else { return marker }
        // A settled previous tree in the start path could already have created its own store.
        // Old journals may lack a verdict even when there was nothing to archive.
        if marker.databaseReplaced != nil {
            let replaced = try replacedFolder(marker)
            if FileManager.default.fileExists(atPath: replaced.path) {
                try flushEngineDirectory(replaced)
                try flushEngineDirectory(layout.root)
            }
        }
        let verified = try recordDatabaseVerified(marker)
        log("Recorded the completed absent-database rollback step.")
        return verified
    }

    private func recordDatabaseVerified(_ marker: EngineInstallMarker) throws -> EngineInstallMarker {
        let verified = marker.databaseRestoreVerified()
        try layout.writeInstallMarker(verified)
        return verified
    }

    private func finish(
        _ marker: EngineInstallMarker, pass: EngineRollbackPass, now: Date, retired: Set<URL>, log: (String) -> Void
    ) throws -> EngineRollbackOutcome {
        let archived = pass.restoredDatabase || (marker.databaseWasAbsent && marker.databaseReplaced != nil)
        let candidate = archived ? try replacedFolder(marker) : nil
        let replaced = candidate.flatMap { FileManager.default.fileExists(atPath: $0.path) ? $0 : nil }
        do {
            try layout.clearInstallMarker()
        } catch {
            log("Engine recovery finished, but its journal could not be removed or flushed (\(error)).")
        }
        layout.removeStaleDiscards(now: now, excluding: retired, log: log)
        return EngineRollbackOutcome(previousEngine: layout.hasEngineTree, replacedDatabase: replaced)
    }

    private func resolveUnknownOrigin(
        _ marker: EngineInstallMarker, backup: URL?, store: EngineDatabaseRestore, log: (String) -> Void
    ) throws -> EngineInstallMarker {
        if let backup {
            let reading = read(backup, role: "database backup", log: log)
            guard let version = reading.version else {
                if reading == .missing { throw EngineRollbackError.backupMissing }
                throw EngineRollbackError.databaseOriginUnknown
            }
            let inferred = marker.withInferredDatabaseVersion(version)
            try layout.writeInstallMarker(inferred)
            return inferred
        }
        guard !store.hasLiveFiles else { throw EngineRollbackError.databaseOriginUnknown }
        return marker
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
            pass: pass,
            archiveNewStore: marker.databaseWasAbsent && !marker.databaseRestored && EngineDatabaseRestore(root: layout.root).hasLiveFiles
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
        let directory = url.deletingLastPathComponent()
        if FileManager.default.fileExists(atPath: directory.path) {
            let info = try directory.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            guard info.isDirectory == true, info.isSymbolicLink == false else { throw EngineLayoutError.invalidBackup }
        }
        for suffix in ["", "-wal", "-shm"] {
            let file = URL(fileURLWithPath: url.path + suffix)
            if (try? FileManager.default.destinationOfSymbolicLink(atPath: file.path)) != nil {
                throw EngineLayoutError.invalidBackup
            }
        }
        return url
    }
}
#endif
