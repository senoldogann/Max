/// Runs one load at a time without losing a request: a refresh asked for
/// while a load runs makes the running caller load once more when it ends,
/// so the last load always starts after the last request.
public struct RefreshGate: Equatable, Sendable {
    private enum Phase: Equatable, Sendable {
        case idle
        case loading
        case loadingThenAgain
    }

    private var phase = Phase.idle

    public init() {}

    /// True while a load runs.
    public var isLoading: Bool {
        phase != .idle
    }

    /// Asks for a load. True when the caller should load now; false when a
    /// running load will cover the request.
    public mutating func ask() -> Bool {
        switch phase {
        case .idle:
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
        case .idle, .loading:
            phase = .idle
            return false
        }
    }
}
