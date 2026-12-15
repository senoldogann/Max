#if os(macOS)
import Foundation
import OSLog

/// A snapshot made while MaxAgent cannot run. Never opens SQLite or writes its live files.
public struct EngineDatabaseBackup: Sendable {
    private static let store = "maxd.sqlite3"
    private static let suffixes = ["", "-wal", "-shm"]
    private static let retained = 3

    private let root: URL

    public init(root: URL) {
        self.root = root
    }

    /// The three files are published together; neither an interrupted copy nor a failed
    /// replacement can leave a new DB beside an old WAL for the same version.
    public func save(oldVersion: String?, now: Date) throws -> URL? {
        let files = FileManager.default
        let liveNames = try files.contentsOfDirectory(atPath: root.path)
        guard liveNames.contains(Self.store) else { return nil }

        let name = Self.fileName(oldVersion)
        let backups = root.appendingPathComponent("backups")
        let stage = root.appendingPathComponent(".max-db-backup-" + UUID().uuidString)
        let hadBackups = liveNames.contains(backups.lastPathComponent)
        let retained: [URL] = if hadBackups { try keep(in: backups, replacing: name) } else { [] }
        try files.createDirectory(at: stage, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { clean(stage) }

        for suffix in Self.suffixes where liveNames.contains(Self.store + suffix) {
            let from = root.appendingPathComponent(Self.store + suffix)
            guard try isRegularFile(from) else { throw EngineLayoutError.invalidBackup }
            let target = stage.appendingPathComponent(name + suffix)
            try files.copyItem(at: from, to: target)
            try files.setAttributes([.posixPermissions: 0o600, .modificationDate: now], ofItemAtPath: target.path)
            try flushEngineFile(target)
        }
        for item in retained {
            try files.linkItem(at: item, to: stage.appendingPathComponent(item.lastPathComponent))
        }

        try flushEngineDirectory(stage)
        if hadBackups {
            try exchangeEngineDirectories(stage, backups)
        } else {
            try files.moveItem(at: stage, to: backups)
        }
        try flushEngineDirectory(root)
        return backups.appendingPathComponent(name)
    }

    private func keep(in backups: URL, replacing name: String) throws -> [URL] {
        let folder = try backups.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard folder.isDirectory == true, folder.isSymbolicLink == false else {
            throw EngineLayoutError.invalidBackup
        }
        let items = try FileManager.default.contentsOfDirectory(
            at: backups, includingPropertiesForKeys: [.contentModificationDateKey, .isRegularFileKey, .isSymbolicLinkKey]
        )
        let primaries = items.filter {
            $0.lastPathComponent.hasPrefix("maxd-") && $0.pathExtension == "sqlite3"
        }
        let allowed = Set(primaries.flatMap { file in Self.suffixes.map { file.lastPathComponent + $0 } })
        // A directory not owned by the updater is never silently replaced.
        for item in items {
            guard allowed.contains(item.lastPathComponent), try isRegularFile(item) else {
                throw EngineLayoutError.invalidBackup
            }
        }
        let versions = try primaries.filter { $0.lastPathComponent != name }.map { item in
            let date = try item.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
            return (name: item.lastPathComponent, date: date ?? .distantPast)
        }
        let newest = versions.sorted {
            $0.date == $1.date ? $0.name > $1.name : $0.date > $1.date
        }.prefix(Self.retained - 1)
        let names = Set(newest.flatMap { version in Self.suffixes.map { version.name + $0 } })
        return items.filter { names.contains($0.lastPathComponent) }
    }

    private func isRegularFile(_ path: URL) throws -> Bool {
        let values = try path.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        return values.isRegularFile == true && values.isSymbolicLink == false
    }

    private func clean(_ stage: URL) {
        do {
            try FileManager.default.removeItem(at: stage)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            // The first successful backup has been renamed, so there is no stage left.
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not remove a retired database backup: \(error.localizedDescription, privacy: .private)")
        }
    }

    static func fileName(_ version: String?) -> String {
        let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.+-_")
        guard let version, !version.isEmpty, version.utf8.count <= 64,
              version.unicodeScalars.allSatisfy(allowed.contains)
        else { return "maxd-previous.sqlite3" }
        return "maxd-\(version).sqlite3"
    }
}
#endif
