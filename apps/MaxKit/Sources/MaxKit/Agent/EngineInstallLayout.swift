#if os(macOS)
import Darwin
import Foundation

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

    public var databaseBackup: URL? {
        guard let name = try? String(contentsOf: backupReceipt(in: engine), encoding: .utf8),
              name.hasPrefix("maxd-"), name.hasSuffix(".sqlite3"),
              !name.contains("/")
        else { return nil }
        return root.appendingPathComponent("backups").appendingPathComponent(name)
    }

    public func recordDatabaseBackup(_ url: URL, in source: URL) throws {
        try url.lastPathComponent.write(to: backupReceipt(in: source), atomically: true, encoding: .utf8)
    }

    public func prepare(_ source: URL, build: String) throws {
        try build.write(to: receipt(in: source), atomically: true, encoding: .utf8)
        try Data().write(to: pending(in: source), options: .atomic)
    }

    public var failedBuild: String? {
        try? String(contentsOf: failedReceipt, encoding: .utf8)
    }

    public func recordFailedBuild(_ build: String) throws {
        try build.write(to: failedReceipt, atomically: true, encoding: .utf8)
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
            try removeIfPresent(backup)
            try removeIfPresent(candidate)
            try FileManager.default.moveItem(at: source, to: candidate)
            if FileManager.default.fileExists(atPath: engine.path) {
                try exchangeEngineDirectories(candidate, engine)
                // If interrupted here, recoverBackup recognises the files in engine.new.
                try recoverBackupLocked()
            } else {
                try FileManager.default.moveItem(at: candidate, to: engine)
            }
        }
    }

    public func recoverBackup() throws {
        try withDataDirectoryLock { try recoverBackupLocked() }
    }

    private func recoverBackupLocked() throws {
        if isPending && FileManager.default.fileExists(atPath: candidate.path) {
            try FileManager.default.moveItem(at: candidate, to: backup)
        }
    }

    public func finish() throws {
        try FileManager.default.removeItem(at: pending(in: engine))
        try removeIfPresent(backup)
    }

    public func rollback(
        beforeRollback: () throws -> Void = {}, restoreDatabase: () -> Void = {}
    ) throws -> Bool {
        try withDataDirectoryLock {
            try beforeRollback()
            try recoverBackupLocked()
            if FileManager.default.fileExists(atPath: backup.path) {
                try exchangeEngineDirectories(backup, engine)
                restoreDatabase()
                return true
            }
            try removeIfPresent(engine)
            return false
        }
    }

    private func withDataDirectoryLock<Result>(_ operation: () throws -> Result) throws -> Result {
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

    private func isAbandonedStageName(_ name: String) -> Bool {
        for prefix in [".engine-prepare-", ".max-db-backup-", ".max-db-restore-"] where name.hasPrefix(prefix) {
            return UUID(uuidString: String(name.dropFirst(prefix.count))) != nil
        }
        return false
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
