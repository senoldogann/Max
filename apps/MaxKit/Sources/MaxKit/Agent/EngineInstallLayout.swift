#if os(macOS)
import Darwin
import Foundation
import OSLog

/// The engine, candidate and backup live on one volume so activation never leaves a gap.
public struct EngineInstallLayout: Sendable {
    public let root: URL

    public init(root: URL) {
        self.root = root
    }

    public var engine: URL { root.appendingPathComponent("engine") }
    public var candidate: URL { root.appendingPathComponent("engine.new") }
    public var backup: URL { root.appendingPathComponent("engine.old") }

    public var isDevelopment: Bool {
        (try? FileManager.default.destinationOfSymbolicLink(atPath: engine.path)) != nil
    }

    public var hasExecutable: Bool {
        FileManager.default.isExecutableFile(atPath: engine.appendingPathComponent(".venv/bin/maxd").path)
    }

    /// The installed tree's build id. A tree installed before build ids holds its marketing
    /// version in the same receipt instead.
    public var build: String? { build(in: engine) }
    public var isPending: Bool { FileManager.default.fileExists(atPath: pending(in: engine).path) }

    public var databaseBackup: URL? { databaseBackupName.flatMap(databaseBackup(named:)) }

    /// The backup file name the installed tree's receipt records, when it is one the updater writes.
    public var databaseBackupName: String? { databaseBackupName(in: engine) }

    func legacyDatabaseBackupName(for failedBuild: String) -> String? {
        guard build(in: backup) == failedBuild else { return nil }
        return databaseBackupName(in: backup)
    }

    private func databaseBackupName(in tree: URL) -> String? {
        guard let name = try? String(contentsOf: backupReceipt(in: tree), encoding: .utf8),
              databaseBackup(named: name) != nil
        else { return nil }
        return name
    }

    /// Only a name the updater writes resolves, and only inside `backups/`.
    public func databaseBackup(named name: String) -> URL? {
        guard name.hasPrefix("maxd-"), name.hasSuffix(".sqlite3"), !name.contains("/") else { return nil }
        return root.appendingPathComponent("backups").appendingPathComponent(name)
    }

    public func recordDatabaseBackup(_ url: URL, in source: URL) throws {
        let receipt = backupReceipt(in: source)
        try url.lastPathComponent.write(to: receipt, atomically: true, encoding: .utf8)
        try flushEngineFile(receipt)
    }

    public func prepare(_ source: URL, build: String) throws {
        try build.write(to: receipt(in: source), atomically: true, encoding: .utf8)
        try Data().write(to: pending(in: source), options: .atomic)
        try flushEngineFile(receipt(in: source))
        try flushEngineFile(pending(in: source))
    }

    public var failedBuild: String? {
        try? String(contentsOf: failedReceipt, encoding: .utf8)
    }

    public func recordFailedBuild(_ build: String) throws {
        try build.write(to: failedReceipt, atomically: true, encoding: .utf8)
        try flushEngineFile(failedReceipt)
        try flushEngineDirectory(root)
    }

    public func clearFailedBuild() throws {
        try removeIfPresent(failedReceipt)
    }

    private var failedReceipt: URL { root.appendingPathComponent(".engine-failed-version") }

    /// The caller has stopped the managed launcher. Keep the daemon's own
    /// lock through any backup and the atomic swap, including when a manually
    /// launched engine does not hold the launcher's running lock.
    public func activate(_ source: URL, beforeSwitch: () throws -> Void = {}) throws {
        try withDataDirectoryLock {
            guard !isDevelopment, !isPending else { throw EngineLayoutError.inUse }
            try beforeSwitch()
            try flushEngineDirectory(source)
            try removeIfPresent(backup)
            try removeIfPresent(candidate)
            try FileManager.default.moveItem(at: source, to: candidate)
            try flushEngineDirectory(root)
            if FileManager.default.fileExists(atPath: engine.path) {
                try exchangeEngineDirectories(candidate, engine)
                try flushEngineDirectory(root)
                // If interrupted here, recoverBackup recognises the files in engine.new.
                try recoverBackupLocked()
            } else {
                try FileManager.default.moveItem(at: candidate, to: engine)
                try flushEngineDirectory(root)
            }
        }
    }

    public func recoverBackup() throws {
        try withDataDirectoryLock { try recoverBackupLocked() }
    }

    private func recoverBackupLocked() throws {
        if isPending && FileManager.default.fileExists(atPath: candidate.path) {
            try FileManager.default.moveItem(at: candidate, to: backup)
            try flushEngineDirectory(root)
        }
    }

    public func finish() throws {
        try FileManager.default.removeItem(at: pending(in: engine))
        try removeIfPresent(backup)
        try flushEngineDirectory(engine)
        try flushEngineDirectory(root)
    }

    func withDataDirectoryLock<Result>(_ operation: () throws -> Result) throws -> Result {
        // Match maxd's DataDirLock. Never remove the file: another process
        // could otherwise lock a new inode while this one is still locked.
        let path = root.appendingPathComponent("maxd.lock").path
        let descriptor = open(path, O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_RDWR, 0o600)
        guard descriptor >= 0 else {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
        defer { close(descriptor) }
        guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else {
            let code = errno
            if code == EWOULDBLOCK { throw EngineLayoutError.busy }
            throw POSIXError(POSIXErrorCode(rawValue: code) ?? .EIO)
        }
        return try operation()
    }

    public func removeAbandonedStages() throws {
        let cutoff = Date().addingTimeInterval(-86_400)
        let files = try FileManager.default.contentsOfDirectory(
            at: root, includingPropertiesForKeys: [.contentModificationDateKey]
        )
        for file in files where isAbandonedStageName(file.lastPathComponent) {
            if let modified = try file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
               modified < cutoff
            {
                try FileManager.default.removeItem(at: file)
            }
        }
    }

    func removeStaleDiscards(now: Date, excluding: Set<URL>, log: (String) -> Void) {
        do {
            let folders = try FileManager.default.contentsOfDirectory(
                at: root, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey, .contentModificationDateKey]
            )
            let prefix = ".engine-discard-"
            for folder in folders where folder.lastPathComponent.hasPrefix(prefix) && !excluding.contains(where: { $0.path == folder.path }) {
                guard UUID(uuidString: String(folder.lastPathComponent.dropFirst(prefix.count))) != nil else { continue }
                do {
                    let info = try folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey, .contentModificationDateKey])
                    if info.isDirectory == true, info.isSymbolicLink == false,
                       let modified = info.contentModificationDate, modified < now.addingTimeInterval(-86_400) {
                        try FileManager.default.removeItem(at: folder)
                    }
                } catch {
                    log("Could not remove a retired engine tree (\(error)).")
                }
            }
        } catch {
            log("Could not list retired engine trees (\(error)).")
        }
    }

    private func isAbandonedStageName(_ name: String) -> Bool {
        for prefix in [".engine-prepare-", ".engine-discard-", ".max-db-backup-", ".max-db-restore-"] where name.hasPrefix(prefix) {
            return UUID(uuidString: String(name.dropFirst(prefix.count))) != nil
        }
        return false
    }

    /// A failed (pending) tree is at `engine`, or in `engine.old` after an earlier rollback
    /// swapped the trees.
    public var hasFailedTree: Bool {
        [engine, backup].contains { FileManager.default.fileExists(atPath: pending(in: $0).path) }
    }

    /// A tree is in the start path MaxAgent executes.
    public var hasEngineTree: Bool { FileManager.default.fileExists(atPath: engine.path) }

    /// A previous (not pending) tree is set aside in `engine.old`.
    public var hasPreviousTreeAside: Bool {
        FileManager.default.fileExists(atPath: backup.path) && !FileManager.default.fileExists(atPath: pending(in: backup).path)
    }

    /// Renames every failed tree out of the start path to `.engine-discard-<uuid>`; the cleanup of
    /// abandoned stages deletes it later. Only a pending tree moves, so repeating it changes nothing.
    public func withdrawFailedTree() throws {
        _ = try withDataDirectoryLock { try withdrawFailedTreeLocked(now: Date()) }
    }

    func withdrawFailedTreeLocked(now: Date) throws -> [URL] {
        try recoverBackupLocked()
        var retired: [URL] = []
        for tree in [engine, backup] where FileManager.default.fileExists(atPath: pending(in: tree).path) {
            let discard = root.appendingPathComponent(".engine-discard-" + UUID().uuidString)
            try FileManager.default.moveItem(at: tree, to: discard)
            retired.append(discard)
            // Timestamp retirement, not the age of the old installed files.
            // If timestamping fails the current pass still excludes this tree from cleanup.
            do {
                try FileManager.default.setAttributes([.modificationDate: now], ofItemAtPath: discard.path)
            } catch {
                Logger(subsystem: "dev.senoldogan.max", category: "engine")
                    .error("Could not timestamp the retired engine: \(error.localizedDescription, privacy: .private)")
            }
            try flushEngineDirectory(root)
        }
        return retired
    }

    /// Takes the previous tree out of the start path into `engine.old`, so no engine can start
    /// while the database is restored. Acts only when `engine` holds a settled tree and
    /// `engine.old` is free.
    public func parkPreviousTree() throws {
        try withDataDirectoryLock { try parkPreviousTreeLocked() }
    }

    func parkPreviousTreeLocked() throws {
        guard hasEngineTree, !isPending, !FileManager.default.fileExists(atPath: backup.path) else { return }
        try FileManager.default.moveItem(at: engine, to: backup)
        try flushEngineDirectory(root)
    }

    /// Puts the previous tree from `engine.old` into the start path; only when the path is free.
    public func restorePreviousTree() throws {
        try withDataDirectoryLock { try restorePreviousTreeLocked() }
    }

    func restorePreviousTreeLocked() throws {
        guard !hasEngineTree, hasPreviousTreeAside else { return }
        try FileManager.default.moveItem(at: backup, to: engine)
        try flushEngineDirectory(root)
    }

    private func build(in directory: URL) -> String? {
        try? String(contentsOf: receipt(in: directory), encoding: .utf8)
    }

    private func receipt(in directory: URL) -> URL {
        directory.appendingPathComponent(".max-version")
    }

    private func pending(in directory: URL) -> URL {
        directory.appendingPathComponent(".max-install-pending")
    }

    private func backupReceipt(in directory: URL) -> URL {
        directory.appendingPathComponent(".max-database-backup")
    }

    private func removeIfPresent(_ path: URL) throws {
        do {
            try FileManager.default.removeItem(at: path)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            // Nothing to clean up.
        }
    }
}

func exchangeEngineDirectories(_ first: URL, _ second: URL) throws {
    guard renameatx_np(AT_FDCWD, first.path, AT_FDCWD, second.path, UInt32(RENAME_SWAP)) == 0 else {
        throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}

public enum EngineLayoutError: Error, Equatable {
    case inUse
    case busy
    case invalidBackup
}
#endif
