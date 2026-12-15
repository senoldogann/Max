#if os(macOS)
import Foundation
import Darwin

/// Puts a pre-update backup back in place of the live store, only while MaxAgent cannot run.
/// Used when an engine is rolled back after the failed one migrated the database, which the
/// restored engine would otherwise refuse at every start. The replaced files are kept.
public struct EngineDatabaseRestore: Sendable {
    private static let suffixes = ["", "-wal", "-shm"]

    private let root: URL

    public init(root: URL) {
        self.root = root
    }

    /// Copies the backup set to a stage first, so the live store is missing only between
    /// renames on one volume. The live store moves into `replaced`, main file first; the
    /// backup's files move in with the main file last. `replaced` may hold the files of an
    /// earlier pass of the same restore: a cut-off restore is resumed into the same folder, and
    /// a file is never moved over one already there. `log` receives a stage it could not remove
    /// (it holds only copies; the cleanup of abandoned stages removes it later).
    public func restore(backup: URL, into replaced: URL, log: (String) -> Void) throws {
        let files = FileManager.default
        let present = Self.suffixes.filter { files.fileExists(atPath: backup.path + $0) }
        guard present.contains("") else { throw EngineLayoutError.invalidBackup }
        let stage = root.appendingPathComponent(".max-db-restore-" + UUID().uuidString)
        try files.createDirectory(at: stage, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer {
            do {
                try files.removeItem(at: stage)
            } catch {
                log("Could not remove the restore stage \(stage.path): \(error).")
            }
        }
        let live = EngineDatabaseSchema.store(in: root)
        for suffix in present {
            let target = stage.appendingPathComponent(live.lastPathComponent + suffix)
            try files.copyItem(atPath: backup.path + suffix, toPath: target.path)
            try files.setAttributes([.posixPermissions: 0o600], ofItemAtPath: target.path)
            try flushEngineFile(target)
        }
        try flushEngineDirectory(stage)
        if hasEntry(replaced.path) {
            let folder = try replaced.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            guard folder.isDirectory == true, folder.isSymbolicLink == false else { throw EngineLayoutError.invalidBackup }
        }
        try removeStagedSidecars(live: live, replaced: replaced, backup: backup)
        try preserveLiveFiles(into: replaced)
        // The main file goes last: while it is missing the restore reads as not done and runs
        // again from the backup, so an interruption never leaves its WAL behind in the stage.
        for suffix in present.reversed() {
            try files.moveItem(
                atPath: stage.appendingPathComponent(live.lastPathComponent + suffix).path, toPath: live.path + suffix
            )
            try flushEngineDirectory(root)
        }
    }

    /// Keep a newly created store or a replaced store and its sidecars in one folder.
    /// A repeat never overwrites a file already archived by an earlier pass.
    func preserveLiveFiles(into replaced: URL) throws {
        let files = FileManager.default
        let live = EngineDatabaseSchema.store(in: root)
        if !files.fileExists(atPath: replaced.path) {
            try files.createDirectory(at: replaced, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
            try flushEngineDirectory(root)
        }
        let info = try replaced.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard info.isDirectory == true, info.isSymbolicLink == false else { throw EngineLayoutError.invalidBackup }
        for suffix in Self.suffixes where hasEntry(live.path + suffix) {
            let from = URL(fileURLWithPath: live.path + suffix)
            let metadata = try from.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            guard metadata.isRegularFile == true, metadata.isSymbolicLink == false else { throw EngineLayoutError.invalidBackup }
            try flushEngineFile(from)
            try files.moveItem(at: from, to: replaced.appendingPathComponent(from.lastPathComponent))
            try flushEngineDirectory(replaced)
            try flushEngineDirectory(root)
        }
        try flushEngineDirectory(replaced)
        try flushEngineDirectory(root)
    }

    var hasLiveFiles: Bool {
        let live = EngineDatabaseSchema.store(in: root)
        return Self.suffixes.contains { hasEntry(live.path + $0) }
    }

    private func hasEntry(_ path: String) -> Bool {
        var info = stat()
        return lstat(path, &info) == 0 || errno != ENOENT
    }

    /// A pass cut off after the backup's sidecars moved in, before its main file did: the live main
    /// file is missing and the replaced folder holds it (it moved first).
    /// - A live `-wal` byte for byte the backup's is a copy of a file that stays in `backups/`. It
    ///   is removed so the copy from this pass takes its place, and is never filed beside the
    ///   replaced store, where SQLite would replay its frames onto a database they do not belong
    ///   to. Any other live `-wal` is the failed engine's and moves into the replaced folder.
    /// - A live `-shm` cannot be told apart by its bytes: the read-only read of the backup's
    ///   version may rewrite the backup's own index. It holds no data (SQLite rebuilds it from the
    ///   `-wal` at the next read-write open), so it is removed in either case.
    private func removeStagedSidecars(live: URL, replaced: URL, backup: URL) throws {
        let files = FileManager.default
        let replacedMain = replaced.appendingPathComponent(live.lastPathComponent)
        guard !files.fileExists(atPath: live.path), files.fileExists(atPath: replacedMain.path) else { return }
        let wal = live.path + "-wal"
        if files.fileExists(atPath: wal), files.fileExists(atPath: backup.path + "-wal"),
           files.contentsEqual(atPath: wal, andPath: backup.path + "-wal") {
            try files.removeItem(atPath: wal)
        }
        if files.fileExists(atPath: live.path + "-shm") { try files.removeItem(atPath: live.path + "-shm") }
    }

    static func stamp(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyyyMMdd'T'HHmmss'Z'"
        return formatter.string(from: date)
    }
}
#endif
