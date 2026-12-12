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

    public var databaseBackup: URL? { databaseBackupName.flatMap(databaseBackup(named:)) }

    /// The backup file name the installed tree's receipt records, when it is one the updater writes.
    public var databaseBackupName: String? {
        guard let name = try? String(contentsOf: backupReceipt(in: engine), encoding: .utf8),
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

    public func activate(_ source: URL) throws {
        guard !isDevelopment, !isPending else { throw EngineLayoutError.inUse }
        try removeIfPresent(backup)
        try removeIfPresent(candidate)
        try FileManager.default.moveItem(at: source, to: candidate)
        if FileManager.default.fileExists(atPath: engine.path) {
            try exchangeEngineDirectories(candidate, engine)
            // If interrupted here, recoverBackup recognises the files in engine.new.
            try recoverBackup()
        } else {
            try FileManager.default.moveItem(at: candidate, to: engine)
        }
    }

    public func recoverBackup() throws {
        if isPending && FileManager.default.fileExists(atPath: candidate.path) {
            try FileManager.default.moveItem(at: candidate, to: backup)
        }
    }

    public func finish() throws {
        try FileManager.default.removeItem(at: pending(in: engine))
        try removeIfPresent(backup)
    }

    /// Puts the previous tree back in place of the pending one, or takes a pending first
    /// install away. Only a pending tree is touched, so repeating it after an interruption, or
    /// after it finished, changes nothing. Returns whether an engine tree is in place.
    public func rollback() throws -> Bool {
        try recoverBackup()
        if isPending {
            if FileManager.default.fileExists(atPath: backup.path) {
                try exchangeEngineDirectories(backup, engine)
            } else {
                // One rename takes the tree away; a partly deleted tree is never left at `engine`.
                let discarded = root.appendingPathComponent(".engine-discard-" + UUID().uuidString)
                try FileManager.default.moveItem(at: engine, to: discarded)
                try FileManager.default.removeItem(at: discarded)
            }
        }
        return FileManager.default.fileExists(atPath: engine.path)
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
    case invalidBackup
}
#endif
