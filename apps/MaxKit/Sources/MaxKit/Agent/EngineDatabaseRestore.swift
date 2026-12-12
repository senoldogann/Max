#if os(macOS)
import Foundation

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
    /// renames on one volume. Returns the folder holding the replaced database.
    public func restore(backup: URL, now: Date) throws -> URL {
        let files = FileManager.default
        let present = Self.suffixes.filter { files.fileExists(atPath: backup.path + $0) }
        guard present.contains("") else { throw EngineLayoutError.invalidBackup }
        let stage = root.appendingPathComponent(".max-db-restore-" + UUID().uuidString)
        try files.createDirectory(at: stage, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? files.removeItem(at: stage) }
        let live = EngineDatabaseSchema.store(in: root)
        for suffix in present {
            let target = stage.appendingPathComponent(live.lastPathComponent + suffix)
            try files.copyItem(atPath: backup.path + suffix, toPath: target.path)
            try files.setAttributes([.posixPermissions: 0o600], ofItemAtPath: target.path)
        }
        let replaced = root.appendingPathComponent("database-replaced-" + Self.stamp(now))
        try files.createDirectory(at: replaced, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        for suffix in Self.suffixes where files.fileExists(atPath: live.path + suffix) {
            try files.moveItem(
                atPath: live.path + suffix, toPath: replaced.appendingPathComponent(live.lastPathComponent + suffix).path
            )
        }
        // The main file goes last: while it is missing the restore reads as not done and runs
        // again from the backup, so an interruption never leaves its WAL behind in the stage.
        for suffix in present.reversed() {
            try files.moveItem(
                atPath: stage.appendingPathComponent(live.lastPathComponent + suffix).path, toPath: live.path + suffix
            )
        }
        return replaced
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
