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
}

/// A window should recheck the engine after its identity can have changed.
public func shouldReconnectAfterEngineInstall(
    from previous: EngineInstallStage, to next: EngineInstallStage
) -> Bool {
    guard previous != next else { return false }
    switch next {
    case .ready, .development, .restored:
        return true
    case .idle, .preparing, .starting, .awaitingApproval, .failed:
        return false
    }
}
