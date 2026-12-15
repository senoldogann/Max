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
