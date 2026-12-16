import Foundation

/// The part of a connection a root has to react to: which of the three
/// states it is in, the device token it holds and the endpoint that
/// token talks to.
///
/// The sessions a screen keeps follow this key. An engine restart writes
/// the same token again, so the token alone cannot say that the connection
/// was away and came back: offline → connected has to read as a change by
/// itself, or the sessions a reconnect built would never be used. A
/// reconnect that stays connected but lands on another endpoint (the Mac
/// moved on the tailnet) keeps phase and token, so the endpoint has to
/// read as a change too, or the segments keep the first client
/// (task 433, N-H-3).
public struct ConnectionKey: Equatable, Sendable {
    /// The three states a root tells apart: one a client can load, one
    /// that is only away, and one that only the owner can bring back.
    public enum Phase: Equatable, Sendable {
        case connected
        case offline
        case closed
    }

    public let phase: Phase
    public let token: String?
    /// The endpoint the client talks to, nil without a client.
    public let endpoint: String?

    public init(phase: Phase, token: String?, endpoint: String? = nil) {
        self.phase = phase
        self.token = token
        self.endpoint = endpoint
    }

    /// Whether the sessions a screen holds survive this state. A
    /// connection that is only away keeps them, so an open schedule
    /// editor sheet keeps its draft while maxd restarts (task 304), and
    /// the segments already built keep their rows; a connection only the
    /// owner can bring back drops them, since nothing they load can work.
    public var keepsSessions: Bool {
        phase == .offline
    }
}
