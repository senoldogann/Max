#if os(macOS)
import Foundation

/// Runs the rollback a rolling-back marker describes, only while MaxAgent cannot start maxd.
/// Every pass starts from what is on disk and the marker's recorded progress, so a pass cut off
/// at any point is finished by the next one, and a finished pass leaves nothing to do. A step
/// that fails throws and leaves the marker and the backup in place.
public struct EngineRollback: Sendable {
    private let layout: EngineInstallLayout

    public init(layout: EngineInstallLayout) {
        self.layout = layout
    }

    /// `log` receives a line for a restore and for every read error the decision treats as a state.
    public func run(now: Date, log: (String) -> Void) throws -> EngineRollbackOutcome {
        guard var marker = try layout.readInstallMarker(), marker.rollingBack else { throw EngineRollbackError.noRollback }
        let backup = try backupURL(marker)
        var restoredThisPass = false
        var treeRestored = false
        while true {
            let state = EngineRollbackState(
                databaseBefore: marker.databaseVersion,
                liveDatabase: read(EngineDatabaseSchema.store(in: layout.root), role: "live database", log: log),
                backup: backup.map { read($0, role: "database backup", log: log) } ?? .missing,
                restoreBegun: marker.databaseReplaced != nil, replacedHoldsStore: try replacedHoldsStore(marker),
                restoreVerified: marker.databaseRestored,
                restoredThisPass: restoredThisPass, failedTreeInPlace: layout.isPending, treeRestored: treeRestored
            )
            switch engineRollbackStep(state) {
            case .restoreTree:
                _ = try layout.rollback()
                treeRestored = true
            case .restoreDatabase:
                guard let backup else { throw EngineRollbackError.backupMissing }
                marker = try beginRestore(marker, now: now)
                let replaced = try replacedFolder(marker)
                try EngineDatabaseRestore(root: layout.root).restore(backup: backup, into: replaced)
                log("Restored the database backup \(backup.lastPathComponent); the replaced database is in \(replaced.lastPathComponent).")
                restoredThisPass = true
            case .recordRestoreVerified:
                marker = marker.databaseRestoreVerified()
                try layout.writeInstallMarker(marker)
            case .clearMarker:
                try layout.clearInstallMarker()
                return EngineRollbackOutcome(
                    previousEngine: FileManager.default.fileExists(atPath: layout.engine.path),
                    replacedDatabase: restoredThisPass ? try replacedFolder(marker) : nil
                )
            case .blocked(let error):
                throw error
            }
        }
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
