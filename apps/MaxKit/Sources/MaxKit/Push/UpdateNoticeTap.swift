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
/// attempt beside it, nor queues a trigger behind it. The attempt is
/// checked first, before the unavailable kind: on the update screen, a
/// tap handled in the one main-actor turn after Try again was pressed
/// and before the reconnect task has run its first step still reads
/// unavailable, and dropping it there would lose the tap when that
/// reconnect succeeds. Waiting is safe because
/// `opensApprovalsAfterUpdateNoticeTap` refuses an unavailable end.
public func updateNoticeTapAction(
    connection: UpdateNoticeTapConnection, isAttemptInFlight: Bool
) -> UpdateNoticeTapAction {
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

/// What the consumer of a waiting tap does with it.
public enum UpdateNoticeWaitingTapAction: Equatable, Sendable {
    /// The tap is spent and Approvals opens.
    case consumeAndOpenApprovals
    /// The tap is spent and nothing opens: the app ended unavailable,
    /// and a sheet would cover the screen that says what to do.
    case consumeOnly
    /// Nothing is spent: no tap is waiting, or the attempt it waits
    /// for is still running.
    case wait
}

/// The consumer's decision, from the waiting flag, whether an attempt
/// is still running, and the connection's kind now.
public func updateNoticeWaitingTapAction(
    opensApprovalsAfterAttempt: Bool,
    isAttemptInFlight: Bool,
    connection: UpdateNoticeTapConnection
) -> UpdateNoticeWaitingTapAction {
    guard opensApprovalsAfterAttempt, !isAttemptInFlight else {
        return .wait
    }
    if opensApprovalsAfterUpdateNoticeTap(connection: connection) {
        return .consumeAndOpenApprovals
    }
    return .consumeOnly
}

/// What the version check of a tap on the update notice found.
public enum UpdateNoticeVersionVerdict: Equatable, Sendable {
    /// Open Approvals and change nothing else.
    case openApprovals
    /// The engine speaks another API version: the side named must update,
    /// and the app becomes unavailable as the connect path makes it.
    case updateNeeded(UpdateSide)
    /// maxd rejected the token the session holds: reconnect as a
    /// rejected token does, and open nothing. Opening Approvals here
    /// would only be taken away again by the chat watch's next poll,
    /// which moves the app to the token-rejected screen.
    case tokenRejected
}

/// The verdict of that version check, from the same `/v1/version` answer
/// and the same `compatibility` the connect path reads. A 426 names its
/// side as at connect, and a 401 is a rejected token. Any other failure
/// opens Approvals and changes nothing: a connection error is told by
/// Approvals' own unavailable view, and another answer reaches the root
/// through the sessions' own polls, as it does without a tap.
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
        switch connectionAttemptOutcome(for: error) {
        case .updateNeeded(let side):
            return .updateNeeded(side)
        case .tokenRejected:
            return .tokenRejected
        default:
            return .openApprovals
        }
    }
}

/// Where a finished version check lands in the root.
public enum UpdateNoticeVersionLanding: Equatable, Sendable {
    /// Open Approvals and change nothing else.
    case openApprovals
    /// Become unavailable naming the side that must update.
    case unavailable(UpdateSide)
    /// Reconnect as a rejected token does, and open nothing.
    case tokenRejected
    /// A connect or reconnect replaced the client while the check ran:
    /// that attempt decides instead, as if the tap had come during it,
    /// so the tap waits for it and the verdict is dropped.
    case deferToAttempt
}

/// The landing of a version check, from whether the client it asked
/// through is still the connection's client, and its verdict.
public func updateNoticeVersionLanding(
    isSameClient: Bool, verdict: UpdateNoticeVersionVerdict
) -> UpdateNoticeVersionLanding {
    guard isSameClient else {
        return .deferToAttempt
    }
    switch verdict {
    case .openApprovals:
        return .openApprovals
    case .updateNeeded(let side):
        return .unavailable(side)
    case .tokenRejected:
        return .tokenRejected
    }
}

/// The destination a tapped push opens once the root knows whether the
/// update screen is up (task 532). While the versions differ that screen
/// is the truth: a tap that would open Approvals (an approval push, or
/// the notice that an answer could not be sent) goes through the version
/// gate the update notice's tap uses, whose `updateNoticeTapAction` does
/// nothing on an unavailable screen and, when a reconnect is running,
/// opens Approvals only if that reconnect leaves the update screen. Every
/// other tap, and every tap off the update screen, opens as it asked.
public func pushDestinationOnScreen(
    _ destination: PushDestination, isUpdateScreenShowing: Bool
) -> PushDestination {
    guard isUpdateScreenShowing, destination == .approvals else {
        return destination
    }
    return .approvalsAfterVersionGate
}
