import Foundation

/// The connection as a tap on the update notice reads it: the notice
/// that a 426 refused the owner's answer from an approval notification.
public enum UpdateNoticeTapConnection: Equatable, Sendable {
    /// A live client: its sessions, and any reply streaming in them, stay.
    case connected
    /// maxd did not answer at the last attempt; the chat keeps its cache.
    case offline
    /// Unavailable (the update-needed screen included) or unpaired: the
    /// screen the owner sees already says what to do, and a tap must not
    /// cover it or run an attempt it did not ask for.
    case unavailable
}

/// What the app does with a tap on the update notice. The tap never forces
/// the update-needed state: the notice may be older than an update the
/// owner has since installed, so only the version gate decides.
public enum UpdateNoticeTapAction: Equatable, Sendable {
    /// Ask the engine for its version with the client the app already has,
    /// keep every session, and open Approvals unless the versions differ.
    case checkVersionThenOpen
    /// Run the reconnect "Try again" runs, then open Approvals unless the
    /// app became unavailable.
    case reconnectThenOpen
    /// A connect or reconnect is running (the first connect of a cold
    /// launch included): start nothing, and open Approvals when that
    /// attempt ends, unless the app became unavailable.
    case openWhenAttemptEnds
    /// Leave the unavailable screen as it is.
    case nothing
}

/// The one decision for a tap on the update notice, from what the root
/// knows at the tap. A running attempt wins over the connection's kind,
/// because that kind is about to change; a tap never starts a second
/// attempt beside it, nor queues a trigger behind it.
public func updateNoticeTapAction(
    connection: UpdateNoticeTapConnection, isAttemptInFlight: Bool
) -> UpdateNoticeTapAction {
    if connection == .unavailable {
        return .nothing
    }
    if isAttemptInFlight {
        return .openWhenAttemptEnds
    }
    switch connection {
    case .connected:
        return .checkVersionThenOpen
    case .offline:
        return .reconnectThenOpen
    case .unavailable:
        return .nothing
    }
}

/// Whether Approvals opens once the attempt a tap waited for has ended:
/// on any screen but an unavailable one, whose message a sheet would cover.
/// Offline opens it too, and its own unavailable view tells the truth.
public func opensApprovalsAfterUpdateNoticeTap(
    connection: UpdateNoticeTapConnection
) -> Bool {
    connection != .unavailable
}

/// What the version check of a tap on the update notice found.
public enum UpdateNoticeVersionVerdict: Equatable, Sendable {
    /// Open Approvals and change nothing else.
    case openApprovals
    /// The engine speaks another API version: the side named must update,
    /// and the app becomes unavailable as the connect path makes it.
    case updateNeeded(UpdateSide)
}

/// The verdict of that version check, from the same `/v1/version` answer
/// and the same `compatibility` the connect path reads. A 426 names its
/// side as at connect. Any other failure opens Approvals and changes
/// nothing: a connection error is told by Approvals' own unavailable
/// view, and a rejected token or another answer reaches the root through
/// the sessions' own polls, as it does without a tap.
public func updateNoticeVersionVerdict(
    server: Result<VersionOut, any Error>, client: ClientVersion
) -> UpdateNoticeVersionVerdict {
    switch server {
    case .success(let info):
        if let side = updateSide(compatibility(server: info, client: client)) {
            return .updateNeeded(side)
        }
        return .openApprovals
    case .failure(let error):
        if case .updateNeeded(let side) = connectionAttemptOutcome(for: error) {
            return .updateNeeded(side)
        }
        return .openApprovals
    }
}
