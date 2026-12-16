/// Runs one load at a time without losing a request: a refresh asked for
/// while a load runs makes the running caller load once more when it ends,
/// so the last load always starts after the last request.
///
/// A caller whose task is cancelled does not run the waiting request: the
/// gate keeps it (`waiting`) and the next caller starts the load. Otherwise
/// the request would run inside the cancelled task, and every `await` in it
/// would throw the cancellation again before anyone could see the answer.
public struct RefreshGate: Equatable, Sendable {
    private enum Phase: Equatable, Sendable {
        case idle
        case loading
        case loadingThenAgain
        /// A request waits for a caller: the load that covered it was
        /// cancelled, and the next `ask()` runs it.
        case waiting
    }

    private var phase = Phase.idle

    public init() {}

    /// True while a load runs, or while a request waits for one.
    public var isLoading: Bool {
        phase != .idle
    }

    /// Asks for a load. True when the caller should load now; false when a
    /// running load will cover the request.
    public mutating func ask() -> Bool {
        switch phase {
        case .idle, .waiting:
            phase = .loading
            return true
        case .loading, .loadingThenAgain:
            phase = .loadingThenAgain
            return false
        }
    }

    /// Ends a load. True when a request arrived during it, so the caller
    /// loads again; false when the gate is idle again.
    public mutating func finish() -> Bool {
        switch phase {
        case .loadingThenAgain:
            phase = .loading
            return true
        case .idle, .loading, .waiting:
            phase = .idle
            return false
        }
    }

    /// Ends a load whose caller was cancelled. A request that arrived during
    /// it stays, for the next caller, instead of running in the cancelled
    /// task; without one the gate is idle.
    public mutating func finishCancelled() {
        switch phase {
        case .loadingThenAgain:
            phase = .waiting
        case .idle, .loading, .waiting:
            phase = .idle
        }
    }
}
