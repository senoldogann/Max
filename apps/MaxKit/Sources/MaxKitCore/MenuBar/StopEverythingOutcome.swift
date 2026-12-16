/// What one Stop everything attempt did, shared by the menu bar panel
/// and the Mac rail (task 728, item 1): the rail used to drop a missing
/// session and a failed request silently.
public enum StopEverythingOutcome: Equatable, Sendable {
    /// maxd answered and stopped this many runs.
    case stopped(count: Int)
    /// No client, a stop already in flight, or a failed request: the
    /// runs may still be going, and the message says why.
    case unconfirmed(message: String)

    public var isConfirmed: Bool {
        if case .stopped = self { return true }
        return false
    }
}

/// Whether a confirmed Stop everything may send, decided at confirm
/// time: the connection can drop while the dialog is up.
public enum StopEverythingAttempt: Equatable, Sendable {
    case send
    case unconfirmedMissingClient
    case unconfirmedAlreadyStopping
}

public func stopEverythingAttempt(
    hasClient: Bool, isStopping: Bool
) -> StopEverythingAttempt {
    if isStopping { return .unconfirmedAlreadyStopping }
    return hasClient ? .send : .unconfirmedMissingClient
}
