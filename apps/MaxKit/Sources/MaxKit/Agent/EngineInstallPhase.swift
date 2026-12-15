import Foundation

/// Everything durable the installer decides from, read once: the marker in
/// the data directory, the installed tree's receipt and pending flag, the
/// failed-build receipt and the schema-refusal receipt. The files stay as
/// they are — an install interrupted by an older build must still resume —
/// but what they mean together is `EngineInstallPhase`, derived here and
/// nowhere else.
public struct EngineInstallSnapshot: Equatable, Sendable {
    public let marker: EngineInstallMarker?
    public let installedBuild: String?
    public let treePending: Bool
    public let hasExecutable: Bool
    public let failedBuild: String?
    public let schemaRefusal: EngineSchemaRefusal?

    public init(
        marker: EngineInstallMarker?, installedBuild: String?, treePending: Bool,
        hasExecutable: Bool, failedBuild: String?, schemaRefusal: EngineSchemaRefusal?
    ) {
        self.marker = marker
        self.installedBuild = installedBuild
        self.treePending = treePending
        self.hasExecutable = hasExecutable
        self.failedBuild = failedBuild
        self.schemaRefusal = schemaRefusal
    }
}

/// Where an engine install stands when a launch (or a retry) looks at it,
/// with the data that phase needs. One value, so the installer switches on
/// the phase instead of re-deriving it from the files at every check.
public enum EngineInstallPhase: Equatable, Sendable {
    /// A rollback was cut off; it is finished before anything else is
    /// decided, whatever tree is in place. The marker is the record the
    /// rollback resumes from.
    case rollingBack(EngineInstallMarker)
    /// A switched tree has no health verdict yet: verify it, or roll it
    /// back. `markerApplies` when the marker belongs to that tree and
    /// carries its pre-activation database version.
    case verifying(installedBuild: String?, markerApplies: Bool)
    /// The settled installed tree is the bundled build and can run.
    case current(build: String)
    /// This bundle already failed once and the owner has not asked to
    /// retry it; nothing is installed on this launch.
    case previouslyFailed(build: String)
    /// This bundle was refused as older than the database; re-check the
    /// database against the recorded schema before preparing it again.
    case schemaRefused(EngineSchemaRefusal)
    /// Prepare and activate the bundled build.
    case installNeeded(bundledBuild: String)
}

/// The phase a snapshot is in for the bundled build. Precedence matters and
/// is the installer's: a cut-off rollback first, then a current tree, then
/// the failed-build gate, then verifying a pending tree, then the schema
/// refusal, then a fresh install.
public func engineInstallPhase(
    _ snapshot: EngineInstallSnapshot, bundledBuild: String, retry: Bool
) -> EngineInstallPhase {
    if let marker = snapshot.marker,
       marker.rollingBack
        || isLegacyRollback(marker, snapshot.installedBuild, snapshot.treePending, snapshot.failedBuild)
    {
        return .rollingBack(marker)
    }
    if engineInstallDecision(
        installed: snapshot.installedBuild, bundled: bundledBuild,
        pending: snapshot.treePending, hasExecutable: snapshot.hasExecutable
    ) == .current {
        return .current(build: bundledBuild)
    }
    if !snapshot.treePending, !retry, snapshot.failedBuild == bundledBuild {
        return .previouslyFailed(build: bundledBuild)
    }
    if snapshot.treePending {
        let applies = snapshot.marker != nil && snapshot.marker?.build == snapshot.installedBuild
        return .verifying(installedBuild: snapshot.installedBuild, markerApplies: applies)
    }
    if let refusal = snapshot.schemaRefusal, refusal.build == bundledBuild {
        return .schemaRefused(refusal)
    }
    return .installNeeded(bundledBuild: bundledBuild)
}

/// A matching legacy failed-build receipt distinguishes an interrupted
/// rollback from a switch that never happened.
func isLegacyRollback(
    _ marker: EngineInstallMarker, _ installed: String?, _ pending: Bool, _ failed: String?
) -> Bool {
    !pending && installed != nil && installed != marker.build && failed == marker.build
}
