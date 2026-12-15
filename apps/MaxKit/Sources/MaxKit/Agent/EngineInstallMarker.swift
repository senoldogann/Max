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
    /// A missing legacy marker is unknown, not proof the store was absent.
    public let databaseWasAbsent: Bool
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
    public init(build: String, databaseVersion: Int?, databaseBackup: String?, rollingBack: Bool,
        databaseWasAbsent: Bool = false
    ) {
        self.init(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: nil, databaseRestored: false, databaseWasAbsent: databaseWasAbsent
        )
    }

    public init(
        build: String, databaseVersion: Int?, databaseBackup: String?, rollingBack: Bool,
        databaseReplaced: String?, databaseRestored: Bool, databaseWasAbsent: Bool = false
    ) {
        self.build = build
        self.databaseVersion = databaseVersion
        self.databaseWasAbsent = databaseWasAbsent && databaseVersion == nil && databaseBackup == nil
        self.databaseBackup = databaseBackup
        self.rollingBack = rollingBack
        self.databaseReplaced = databaseReplaced
        self.databaseRestored = databaseRestored
    }

    private enum CodingKeys: String, CodingKey {
        case build, databaseVersion, databaseWasAbsent, databaseBackup, rollingBack, databaseReplaced, databaseRestored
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
            databaseRestored: try container.decodeIfPresent(Bool.self, forKey: .databaseRestored) ?? false,
            databaseWasAbsent: try container.decodeIfPresent(Bool.self, forKey: .databaseWasAbsent) ?? false
        )
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(build, forKey: .build)
        try container.encodeIfPresent(databaseVersion, forKey: .databaseVersion)
        try container.encodeIfPresent(databaseBackup, forKey: .databaseBackup)
        try container.encode(rollingBack, forKey: .rollingBack)
        try container.encodeIfPresent(databaseReplaced, forKey: .databaseReplaced)
        try container.encode(databaseRestored, forKey: .databaseRestored)
        if databaseWasAbsent { try container.encode(true, forKey: .databaseWasAbsent) }
    }

    /// The same install, now being rolled back; `backup` names the copy to restore, if any.
    /// Progress already recorded is kept.
    public func beginningRollback(backup: String?) -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: backup, rollingBack: true,
            databaseReplaced: databaseReplaced, databaseRestored: databaseRestored, databaseWasAbsent: databaseWasAbsent
        )
    }

    /// The database restore has begun; `folder` receives the replaced store.
    public func restoringDatabase(into folder: String) -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: folder, databaseRestored: false, databaseWasAbsent: databaseWasAbsent
        )
    }

    /// The restored store reported the recorded version.
    public func databaseRestoreVerified() -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: databaseVersion, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: databaseReplaced, databaseRestored: true, databaseWasAbsent: databaseWasAbsent
        )
    }
    func withInferredDatabaseVersion(_ version: Int) -> EngineInstallMarker {
        EngineInstallMarker(
            build: build, databaseVersion: version, databaseBackup: databaseBackup, rollingBack: rollingBack,
            databaseReplaced: databaseReplaced, databaseRestored: databaseRestored
        )
    }

}

/// The marker a failed verdict writes before anything is undone: the recorded marker when it
/// belongs to the failed build, otherwise one with an unknown pre-switch database state.
/// The backup is the one the marker names,
/// or else the one the failed tree's receipt names.
public func engineRollbackMarker(
    recorded: EngineInstallMarker?, failedBuild: String, receiptBackup: String?
) -> EngineInstallMarker {
    if let recorded, recorded.build == failedBuild {
        let backup = recorded.databaseBackup ?? receiptBackup
        // A matching original pre-switch record, unlike a synthetic legacy rollback marker,
        // could only omit the version and the backup when the database did not yet exist.
        if !recorded.rollingBack, recorded.databaseVersion == nil, backup == nil {
            return EngineInstallMarker(
                build: failedBuild, databaseVersion: nil, databaseBackup: nil, rollingBack: true, databaseWasAbsent: true
            )
        }
        return recorded.beginningRollback(backup: backup)
    }
    return EngineInstallMarker(build: failedBuild, databaseVersion: nil, databaseBackup: receiptBackup, rollingBack: true)
}

/// What a launch does about an earlier install before deciding on a new one.
public struct EngineResumePlan: Equatable, Sendable {
    /// An activated tree has no health verdict yet: verify it, or roll it back.
    public let verify: Bool
    /// The marker belongs to that tree; it carries the pre-activation database version.
    public let markerApplies: Bool
    /// A rollback was cut off; it is finished before anything else is decided.
    public let finishRollback: Bool
}

/// The resume half of `engineInstallPhase`, for callers that only finish an
/// earlier install. Validate the database and backup later, under the data lease.
public func engineResumePlan(
    marker: EngineInstallMarker?, installedBuild: String?, treePending: Bool, failedBuild: String? = nil
) -> EngineResumePlan {
    // No bundle is being decided on: an empty build id matches no receipt,
    // and a tree without an executable is never current.
    let phase = engineInstallPhase(
        EngineInstallSnapshot(
            marker: marker, installedBuild: installedBuild, treePending: treePending,
            hasExecutable: false, failedBuild: failedBuild, schemaRefusal: nil
        ),
        bundledBuild: "", retry: false
    )
    switch phase {
    case .rollingBack:
        return EngineResumePlan(verify: false, markerApplies: true, finishRollback: true)
    case .verifying(_, let markerApplies):
        return EngineResumePlan(verify: true, markerApplies: markerApplies, finishRollback: false)
    case .current, .previouslyFailed, .schemaRefused, .installNeeded:
        return EngineResumePlan(verify: false, markerApplies: false, finishRollback: false)
    }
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
        try flushEngineFile(installMarkerURL)
        try flushEngineDirectory(root)
    }

    public func clearInstallMarker() throws {
        do {
            try FileManager.default.removeItem(at: installMarkerURL)
            try flushEngineDirectory(root)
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
