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

    /// A marker for a switch that has not been judged, with no backup recorded in it.
    public init(build: String, databaseVersion: Int?) {
        self.init(build: build, databaseVersion: databaseVersion, databaseBackup: nil, rollingBack: false)
    }

    public init(build: String, databaseVersion: Int?, databaseBackup: String?, rollingBack: Bool) {
        self.build = build
        self.databaseVersion = databaseVersion
        self.databaseBackup = databaseBackup
        self.rollingBack = rollingBack
    }

    /// A marker written before `databaseBackup` and `rollingBack` existed still decodes.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            build: try container.decode(String.self, forKey: .build),
            databaseVersion: try container.decodeIfPresent(Int.self, forKey: .databaseVersion),
            databaseBackup: try container.decodeIfPresent(String.self, forKey: .databaseBackup),
            rollingBack: try container.decodeIfPresent(Bool.self, forKey: .rollingBack) ?? false
        )
    }

    /// The same install, now being rolled back; `backup` names the copy to restore, if any.
    public func beginningRollback(backup: String?) -> EngineInstallMarker {
        EngineInstallMarker(build: build, databaseVersion: databaseVersion, databaseBackup: backup, rollingBack: true)
    }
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
/// the pending tree whose build it names; any other marker, or one that cannot be read, is stale.
/// A rolling-back marker is never stale, whatever tree is in place: it is all that is left to
/// tell the next launch that the database or the tree still has to go back.
public func engineResumePlan(
    markerPresent: Bool, marker: EngineInstallMarker?, installedBuild: String?, treePending: Bool
) -> EngineResumePlan {
    if let marker, marker.rollingBack {
        return EngineResumePlan(verify: false, markerApplies: true, discardMarker: false, finishRollback: true)
    }
    let applies = marker != nil && treePending && marker?.build == installedBuild
    return EngineResumePlan(
        verify: treePending, markerApplies: applies, discardMarker: markerPresent && !applies, finishRollback: false
    )
}

#if os(macOS)
extension EngineInstallLayout {
    public var installMarkerURL: URL { root.appendingPathComponent(".engine-install-verifying") }

    /// A missing or unreadable marker reads as none: an unreadable one cannot license a restore.
    public var installMarker: EngineInstallMarker? {
        guard let data = try? Data(contentsOf: installMarkerURL) else { return nil }
        return try? JSONDecoder().decode(EngineInstallMarker.self, from: data)
    }

    public var hasInstallMarker: Bool { FileManager.default.fileExists(atPath: installMarkerURL.path) }

    public func writeInstallMarker(_ marker: EngineInstallMarker) throws {
        try JSONEncoder().encode(marker).write(to: installMarkerURL, options: .atomic)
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
