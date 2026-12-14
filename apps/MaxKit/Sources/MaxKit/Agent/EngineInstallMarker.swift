import Foundation

/// Written to the data directory just before the engine trees switch and removed once the
/// health verdict is in, so a launch after a killed installer knows a switch awaits its
/// verdict and what the database looked like before it. A failed verdict rewrites it with
/// `rollingBack` before anything is undone, and it stays until the rollback is complete.
public struct EngineInstallMarker: Codable, Equatable, Sendable {
    /// The build id of the tree being activated.
    public let build: String
    /// The database's `PRAGMA user_version` with the old engine stopped; nil without a database.
    public let databaseVersion: Int?
    /// The file name in `backups/` of the copy taken before the switch; nil without one.
    public let databaseBackup: String?
    /// The verdict failed and the rollback has begun; the next launch finishes it.
    public let rollingBack: Bool
    /// The `database-replaced-*` folder of a database restore that has begun, recorded before
    /// its first file moves, so a restore resumed later keeps every replaced file in one folder.
    public let databaseReplaced: String?
    /// The restored store reported `databaseVersion`; it is never restored again.
    public let databaseRestored: Bool

    /// A marker for a switch that has not been judged, with no backup recorded in it.
    public init(build: String, databaseVersion: Int?) {
        self.init(build: build, databaseVersion: databaseVersion, databaseBackup: nil, rollingBack: false)
    }

    /// A marker with no database restore begun.
    public init(build: String, databaseVersion: Int?, databaseBackup: String?, rollingBack: Bool) {
        self.init(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: nil, databaseRestored: false
        )
    }

    public init(
        build: String, databaseVersion: Int?, databaseBackup: String?, rollingBack: Bool,
        databaseReplaced: String?, databaseRestored: Bool
    ) {
        self.build = build
        self.databaseVersion = databaseVersion
        self.databaseBackup = databaseBackup
        self.rollingBack = rollingBack
        self.databaseReplaced = databaseReplaced
        self.databaseRestored = databaseRestored
    }

    /// A marker written before the rollback fields existed still decodes.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            build: try container.decode(String.self, forKey: .build),
            databaseVersion: try container.decodeIfPresent(Int.self, forKey: .databaseVersion),
            databaseBackup: try container.decodeIfPresent(String.self, forKey: .databaseBackup),
            rollingBack: try container.decodeIfPresent(Bool.self, forKey: .rollingBack) ?? false,
            databaseReplaced: try container.decodeIfPresent(String.self, forKey: .databaseReplaced),
            databaseRestored: try container.decodeIfPresent(Bool.self, forKey: .databaseRestored) ?? false
        )
    }

    /// The same install, now being rolled back; `backup` names the copy to restore, if any.
    /// Progress already recorded is kept.
    public func beginningRollback(backup: String?) -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: backup, rollingBack: true,
            databaseReplaced: databaseReplaced, databaseRestored: databaseRestored
        )
    }

    /// The database restore has begun; `folder` receives the replaced store.
    public func restoringDatabase(into folder: String) -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: folder, databaseRestored: false
        )
    }

    /// The restored store reported the recorded version.
    public func databaseRestoreVerified() -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: databaseReplaced, databaseRestored: true
        )
    }
}

/// The marker a failed verdict writes before anything is undone: the recorded marker when it
/// belongs to the failed build, otherwise one without a database version (nothing is known about
/// the database before the switch, so it is left alone). The backup is the one the marker names,
/// or else the one the failed tree's receipt names.
public func engineRollbackMarker(
    recorded: EngineInstallMarker?, failedBuild: String, receiptBackup: String?
) -> EngineInstallMarker {
    let marker = recorded.flatMap { $0.build == failedBuild ? $0 : nil }
        ?? EngineInstallMarker(build: failedBuild, databaseVersion: nil)
    return marker.beginningRollback(backup: marker.databaseBackup ?? receiptBackup)
}

/// What a launch does about an earlier install before deciding on a new one.
public struct EngineResumePlan: Equatable, Sendable {
    /// An activated tree has no health verdict yet: verify it, or roll it back.
    public let verify: Bool
    /// The marker belongs to that tree; it carries the pre-activation database version.
    public let markerApplies: Bool
    /// The marker outlived its install (the switch never happened, or the verdict is in).
    public let discardMarker: Bool
    /// A rollback was cut off; it is finished before anything else is decided.
    public let finishRollback: Bool
}

/// The tree's own pending flag decides whether to verify, as it did before the marker existed
/// (an install from an older app has a pending tree and no marker). The marker applies only to
/// the pending tree whose build it names; any other marker is stale. A marker that cannot be
/// read never reaches this decision: reading it fails, and the file stays for the owner to see.
/// A rolling-back marker is never stale, whatever tree is in place: it is all that is left to
/// tell the next launch that the database or the tree still has to go back.
public func engineResumePlan(
    marker: EngineInstallMarker?, installedBuild: String?, treePending: Bool
) -> EngineResumePlan {
    if let marker, marker.rollingBack {
        return EngineResumePlan(verify: false, markerApplies: true, discardMarker: false, finishRollback: true)
    }
    let applies = marker != nil && treePending && marker?.build == installedBuild
    return EngineResumePlan(
        verify: treePending, markerApplies: applies, discardMarker: marker != nil && !applies, finishRollback: false
    )
}

#if os(macOS)
extension EngineInstallLayout {
    public var installMarkerURL: URL { root.appendingPathComponent(".engine-install-verifying") }

    /// Nil only when there is no marker. A marker that is present but cannot be read or decoded
    /// throws: it may be the only record of a rollback in progress, so it is never read as none.
    public func readInstallMarker() throws -> EngineInstallMarker? {
        let data: Data
        do {
            data = try Data(contentsOf: installMarkerURL)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return nil
        }
        return try JSONDecoder().decode(EngineInstallMarker.self, from: data)
    }

    public var hasInstallMarker: Bool { FileManager.default.fileExists(atPath: installMarkerURL.path) }

    /// Keys are sorted, so the same marker is always the same bytes on disk.
    public func writeInstallMarker(_ marker: EngineInstallMarker) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        try encoder.encode(marker).write(to: installMarkerURL, options: .atomic)
    }

    public func clearInstallMarker() throws {
        do {
            try FileManager.default.removeItem(at: installMarkerURL)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            // Already cleared.
        }
    }

    public var schemaRefusal: EngineSchemaRefusal? {
        guard let text = try? String(contentsOf: schemaRefusalURL, encoding: .utf8) else { return nil }
        return EngineSchemaRefusal(receipt: text)
    }

    public func recordSchemaRefusal(_ refusal: EngineSchemaRefusal) throws {
        try refusal.receipt.write(to: schemaRefusalURL, atomically: true, encoding: .utf8)
    }

    public func clearSchemaRefusal() throws {
        do {
            try FileManager.default.removeItem(at: schemaRefusalURL)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            // No refusal recorded.
        }
    }

    private var schemaRefusalURL: URL { root.appendingPathComponent(".engine-schema-refused") }
}
#endif
