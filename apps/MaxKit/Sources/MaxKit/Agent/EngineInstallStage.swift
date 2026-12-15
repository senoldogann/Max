/// Installer progress. A verified rollback leaves a running engine but is still a failed update.
public enum EngineInstallStage: Equatable, Sendable {
    case idle
    case preparing
    case starting
    case awaitingApproval
    case ready
    case development
    case restored(String)
    case failed(String)
    /// Recovery stopped part-way and the files it needs are kept: the owner
    /// is offered the recovery folder and a retry after repair, not a plain
    /// retry. Carried by the stage itself, so no second flag can disagree
    /// with it about whether recovery is blocked.
    case recoveryBlocked(String)

    /// True when the owner is offered the recovery folder and a retry
    /// after repair instead of a plain retry.
    public var isRecoveryBlocked: Bool {
        if case .recoveryBlocked = self { return true }
        return false
    }
}

/// What kind of failure ended an install, as far as the owner's way out
/// depends on it. The Mac app classifies its own failure type into this and
/// keeps the words; the stage the owner sees is `engineInstallFailureStage`.
public enum EngineInstallFailureKind: Equatable, Sendable {
    /// The previous engine is back and healthy; the update itself failed.
    case restored
    /// Recovery stopped on its files (blocked, or the backup is unusable)
    /// and kept them for a retry after repair.
    case recoveryStopped
    /// A rollback did not end with a healthy previous engine. `resumable`
    /// when the rolling-back marker remains, so a retry after repair picks
    /// the rollback up again; false when the rollback finished and only the
    /// previous engine's health check failed, or when nothing recorded the
    /// rollback, so the next launch rechecks the install from scratch.
    case rollbackFailed(resumable: Bool)
    /// Any other failure: a plain retry.
    case failed
}

/// The stage an install failure leaves, with the owner's message. Only a
/// recovery that kept files to resume from offers the recovery folder and a
/// retry after repair; a rollback with nothing left to resume is a plain
/// failure, so the owner is not sent to repair files that do not matter.
public func engineInstallFailureStage(
    _ kind: EngineInstallFailureKind, message: String
) -> EngineInstallStage {
    switch kind {
    case .restored:
        return .restored(message)
    case .recoveryStopped, .rollbackFailed(resumable: true):
        return .recoveryBlocked(message)
    case .rollbackFailed(resumable: false), .failed:
        return .failed(message)
    }
}

/// A window should recheck the engine after its identity can have changed.
///
/// Straight from idle to ready (or the development engine), the installer
/// found the engine current and neither replaced nor restarted it, so the
/// window's launch connect already saw this engine: a second connect would
/// only load the chat twice. A launch connect that missed the engine still
/// recovers: an offline chat's watch reconnects when maxd answers.
public func shouldReconnectAfterEngineInstall(
    from previous: EngineInstallStage, to next: EngineInstallStage
) -> Bool {
    guard previous != next else { return false }
    if previous == .idle, next == .ready || next == .development { return false }
    switch next {
    case .ready, .development, .restored:
        return true
    case .idle, .preparing, .starting, .awaitingApproval, .failed, .recoveryBlocked:
        return false
    }
}
