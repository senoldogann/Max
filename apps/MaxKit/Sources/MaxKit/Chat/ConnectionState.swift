import Foundation

/// Whether the chat can reach maxd, as the connection watch observes it.
///
/// This is reachability alone, for the roots: the session's own state is
/// `ChatSessionConnection`, which also says whether the chat on screen is
/// connected or read-only, and this is derived from it.
public enum ChatConnectionState: Equatable, Sendable {
    /// maxd answered an authenticated call.
    case live
    /// maxd did not answer: the chat shows its cached history read-only.
    case lost
    /// maxd answered but rejected the device token, so a fresh client is
    /// needed: the app reconnects with the token maxd last wrote instead
    /// of polling with one maxd no longer accepts.
    case staleToken
    /// maxd now speaks another API version, or refused this build's
    /// version with 426 mid-session: the same update-needed state the
    /// version gate shows at connect, naming the side to update. The
    /// roots leave the chat for that state; nothing retries into it.
    case updateNeeded(UpdateSide)
}

/// The chat session's connection as one value (task 430): reachability
/// and what the screen shows derive from it, so the stuck combination
/// the audit found — live reachability beside a disconnected, writable
/// chat no poll could move — cannot be built. A start maxd answered
/// with an error is `.failed`, not live: the watch's next reachable
/// poll is a real transition out of it and connects the chat.
enum ChatSessionConnection: Equatable {
    /// No start has finished yet.
    case starting
    /// maxd answered and the chat on screen is its live chat.
    case live
    /// maxd answered with an error, or an answer the app could not
    /// read: the failure shows, the chat is not read-only, and it is
    /// not connected either.
    case failed
    /// maxd did not answer. Read-only when the transcript on screen is
    /// cached history; a start with no cache to show keeps its failure
    /// writable until the watch confirms the loss.
    case lost(readOnly: Bool)
    /// maxd rejected the device token: read-only, as `ChatConnectionState.staleToken`.
    case staleToken
    /// Another API version: read-only, as `ChatConnectionState.updateNeeded`.
    case updateNeeded(UpdateSide)

    /// The reachability the roots route on.
    var reachability: ChatConnectionState {
        switch self {
        case .starting, .live, .failed: .live
        case .lost: .lost
        case .staleToken: .staleToken
        case .updateNeeded(let side): .updateNeeded(side)
        }
    }

    var isConnected: Bool { self == .live }

    var isReadOnly: Bool {
        switch self {
        case .lost(let readOnly): readOnly
        case .staleToken, .updateNeeded: true
        case .starting, .live, .failed: false
        }
    }
}

/// What one probe of maxd found.
///
/// Any HTTP answer means maxd is up, even a 500: the engine answered. Only a
/// transport failure means it is gone, and only a 401 means the token is.
public enum ConnectionSignal: Equatable, Sendable {
    /// An authenticated call answered.
    case reachable
    /// The request never reached maxd.
    case unreachable
    /// maxd answered 401: it is up, but this token is no longer accepted.
    case unauthorized
    /// maxd's API version no longer matches this build's, or it answered
    /// 426: the side that must update.
    case updateNeeded(UpdateSide)
}

/// The connection state after one signal, as a pure function of the state
/// and the signal. A reachable engine is live whatever the state was; a
/// rejected token always needs a fresh client; anything else unreachable
/// is lost.
///
/// The watch feeds this one signal at a time: a successful poll is
/// `.reachable`, two failed polls in a row are one `.unreachable`, and a
/// 401 is `.unauthorized`. The session reloads the conversation on the
/// lost-to-live step, so the state alone never promises fresh messages.
public func resolveConnectionTransition(
    state: ChatConnectionState,
    signal: ConnectionSignal
) -> ChatConnectionState {
    switch (state, signal) {
    case (_, .reachable):
        return .live
    case (_, .unauthorized):
        return .staleToken
    case (_, .updateNeeded(let side)):
        return .updateNeeded(side)
    case (.live, .unreachable), (.lost, .unreachable),
        (.staleToken, .unreachable), (.updateNeeded, .unreachable):
        return .lost
    }
}

/// What one attempt to connect to maxd found, before the app decides what
/// to show. The version check is not part of this yet: when it lands, an
/// incompatible API joins as one more case here and one more transition
/// below, and the roots keep routing every outcome through the same
/// function instead of growing a second decision.
public enum ConnectionAttemptOutcome: Equatable, Sendable {
    /// maxd answered an authenticated call.
    case connected
    /// The request never reached maxd.
    case connectionError
    /// maxd answered 401: it is up, but this token is no longer accepted.
    case tokenRejected
    /// The bearer is still waiting for the Mac owner's pairing decision.
    case waitingForPairing
    /// maxd answered 426: it no longer speaks this build's API version,
    /// so the side it names must update.
    case updateNeeded(UpdateSide)
    /// The Mac's address did not resolve: Tailscale is off on this
    /// iPhone. Unlike a plain connection error, this state names the
    /// switch to turn on, and still offers Try again.
    case tailnetUnreachable
    /// maxd answered another HTTP error.
    case httpError(statusCode: Int)
    /// The attempt failed some other way, such as an undecodable answer.
    case otherError
}

/// Where one connection attempt leaves the app, as a pure function of its
/// outcome. Only a connection error opens the chat offline, on its cached
/// history; a rejected token and every other failure are unavailable with
/// a reason, and no chat session is started for them. An engine that
/// answers with another API version is unavailable too, before any
/// conversation data loads, naming the side to update.
public enum ConnectionAttemptTransition: Equatable, Sendable {
    case openChat
    case openOffline
    case unavailableTokenRejected
    case waitingForPairing
    case unavailableHTTPError(statusCode: Int)
    case unavailableOtherError
    case unavailableUpdateNeeded(UpdateSide)
    /// Unavailable because the Mac's address did not resolve, which needs
    /// its own heading and body: the owner must turn Tailscale on.
    case unavailableTailnet
}

/// The transition for one connection attempt outcome.
public func resolveConnectionAttempt(
    outcome: ConnectionAttemptOutcome
) -> ConnectionAttemptTransition {
    switch outcome {
    case .connected:
        return .openChat
    case .connectionError:
        return .openOffline
    case .tokenRejected:
        return .unavailableTokenRejected
    case .waitingForPairing:
        return .waitingForPairing
    case .updateNeeded(let side):
        return .unavailableUpdateNeeded(side)
    case .tailnetUnreachable:
        return .unavailableTailnet
    case .httpError(let statusCode):
        return .unavailableHTTPError(statusCode: statusCode)
    case .otherError:
        return .unavailableOtherError
    }
}

/// The one way back the unavailable screen offers.
public enum UnavailableAction: Equatable, Sendable {
    /// The stored pairing is dead: clear it and pair again.
    case pairAgain
    /// maxd did not answer, answered with an error, or answered with
    /// something this build cannot read: build a fresh connection and
    /// try again.
    case tryAgain
}

/// The way back from a screen that has no session, for one connection
/// attempt transition, or nil for a transition that opens the chat live.
/// A rejected token pairs again; any other failure tries again, so no
/// answer from maxd leaves the owner on a screen only a relaunch can
/// leave. Opening offline tries again too: the chat opens on its cached
/// history, but every other screen has no session, so it needs the same
/// way back as the unavailable screens.
public func unavailableAction(
    transition: ConnectionAttemptTransition
) -> UnavailableAction? {
    switch transition {
    case .unavailableTokenRejected:
        return .pairAgain
    case .unavailableHTTPError, .unavailableOtherError, .unavailableUpdateNeeded,
        .unavailableTailnet, .openOffline:
        // After updating Max on the Mac the owner tries again here; an
        // app update relaunches the app anyway.
        return .tryAgain
    case .openChat, .waitingForPairing:
        return nil
    }
}

/// The outcome of a failed connection attempt, from its error: a transport
/// failure is a connection error, a 401 is a rejected token, a 426 is an
/// app update, any other HTTP answer keeps its status code, and the rest
/// is an other error.
public func connectionAttemptOutcome(for error: Error) -> ConnectionAttemptOutcome {
    // The tailnet failure is checked first: it counts as a connection error
    // for the chat watch, but at connect it is its own state.
    if let clientError = error as? MaxClientError, case .tailnetUnreachable = clientError {
        return .tailnetUnreachable
    }
    if isWaitingForApproval(error) { return .waitingForPairing }
    if isConnectionError(error) {
        return .connectionError
    }
    if let clientError = error as? MaxClientError {
        switch clientError {
        case .updateNeeded(let body):
            return .updateNeeded(
                updateNeededSide(body: body, client: .current)
            )
        case .deviceTokenRejected:
            return .tokenRejected
        case .http(let statusCode, let body):
            if statusCode == 426 {
                return .updateNeeded(
                    updateNeededSide(body: body, client: .current)
                )
            }
            return .httpError(statusCode: statusCode)
        default:
            return .otherError
        }
    }
    return .otherError
}

/// Why the app is reconnecting: maxd came back, or it rejected the token
/// the current session holds. The rejected token travels with the trigger
/// so the candidate token can be compared against it; it is nil when the
/// session never held one.
public enum ReconnectTrigger: Equatable, Sendable {
    case engineBack
    case tokenRejected(String?)
}

/// Whether a reconnect may start a session with the candidate token it
/// just read, or must stop as unavailable instead.
public enum ReconnectCandidateDecision: Equatable, Sendable {
    case start
    case unavailableTokenRejected
}

/// The decision for one reconnect candidate. Reconnecting after a
/// rejection with the very token maxd just rejected would only be
/// rejected again, so it stops as unavailable and starts no session; a
/// different token, or maxd coming back, starts.
public func resolveReconnectCandidate(
    trigger: ReconnectTrigger,
    candidateToken: String
) -> ReconnectCandidateDecision {
    if case .tokenRejected(let rejectedToken) = trigger,
        let rejectedToken,
        rejectedToken == candidateToken
    {
        return .unavailableTokenRejected
    }
    return .start
}

/// One request a root's reconnect machine can run or queue: a kind only,
/// never a captured session, resolved by the adapter at attempt start.
public protocol ReconnectRequest: Equatable, Sendable {
    /// The one pending request after `newer` arrives behind this one.
    func merged(with newer: Self) -> Self
}

extension ReconnectTrigger: ReconnectRequest {
    /// The latest trigger wins the pending slot.
    public func merged(with newer: ReconnectTrigger) -> ReconnectTrigger { newer }
}

/// What one Mac connect attempt is for. Recovery and the retry spinner
/// are sticky when requests merge; an erase clears both.
public enum MacConnectRequest: ReconnectRequest {
    case connect(recoverOfflineChat: Bool, retry: Bool)
    case afterErase

    public var recoversOfflineChat: Bool {
        if case .connect(let recover, _) = self { return recover }
        return false
    }

    public var isRetry: Bool {
        if case .connect(_, let retry) = self { return retry }
        return false
    }

    public func merged(with newer: MacConnectRequest) -> MacConnectRequest {
        if self == .afterErase || newer == .afterErase { return .afterErase }
        return .connect(
            recoverOfflineChat: recoversOfflineChat || newer.recoversOfflineChat,
            retry: isRetry || newer.isRetry
        )
    }
}

/// The reconnect sequencing both roots share (task 433): at most one
/// attempt runs, a request during one queues as the one pending request
/// instead of dropping, and finishing hands it back unless the ending
/// makes it stale. The iPhone drops it after an unavailable ending; the
/// Mac keeps it, as its pending request is a new engine or an erase.
public enum ReconnectMachineState<Request: ReconnectRequest>: Equatable, Sendable {
    case idle
    case connecting(current: Request, pending: Request?)
}

/// What can happen to a reconnect machine.
public enum ReconnectMachineEvent<Request: ReconnectRequest>: Equatable, Sendable {
    case request(Request)
    /// The attempt ended; the adapter decides `dropPending` from the
    /// state it re-reads after its last await.
    case finish(dropPending: Bool)
    /// The root went away: drop the pending request, keep the attempt.
    case cancelPending
}

/// What the adapter does after one event.
public enum ReconnectMachineEffect<Request: ReconnectRequest>: Equatable, Sendable {
    case none
    case run(Request)
}

/// The one reconnect transition, as a pure function of state and event.
public func reconnectMachineTransition<Request: ReconnectRequest>(
    state: ReconnectMachineState<Request>,
    event: ReconnectMachineEvent<Request>
) -> (state: ReconnectMachineState<Request>, effect: ReconnectMachineEffect<Request>) {
    switch (state, event) {
    case (.idle, .request(let request)):
        return (.connecting(current: request, pending: nil), .run(request))
    case (.connecting(let current, let pending), .request(let request)):
        let queued = pending?.merged(with: request) ?? request
        return (.connecting(current: current, pending: queued), .none)
    case (.connecting(_, let pending?), .finish(dropPending: false)):
        return (.connecting(current: pending, pending: nil), .run(pending))
    case (.connecting(let current, _), .cancelPending):
        return (.connecting(current: current, pending: nil), .none)
    case (.connecting, .finish), (.idle, .finish), (.idle, .cancelPending):
        return (.idle, .none)
    }
}

/// A root's reconnect machine: the state above, one event at a time.
public struct ReconnectMachine<Request: ReconnectRequest>: Equatable, Sendable {
    public private(set) var state: ReconnectMachineState<Request> = .idle

    public init() {}

    public var isConnecting: Bool {
        if case .connecting = state { true } else { false }
    }

    public var currentRequest: Request? {
        if case .connecting(let current, _) = state { current } else { nil }
    }

    public var pendingRequest: Request? {
        if case .connecting(_, let pending) = state { pending } else { nil }
    }

    @discardableResult
    public mutating func apply(
        _ event: ReconnectMachineEvent<Request>
    ) -> ReconnectMachineEffect<Request> {
        let transition = reconnectMachineTransition(state: state, event: event)
        state = transition.state
        return transition.effect
    }
}
