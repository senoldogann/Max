import Foundation

/// The composer pill's pure rules (task 830): when it shows, when the
/// chat refetches the policy behind it, and what a failed refetch
/// leaves on screen. The fetch itself is the session's thin adapter;
/// these decide only from values, so they test on Linux.

/// How old the last policy fetch may be before a watch poll refetches
/// it. Appearing and returning to the foreground refetch at once;
/// this bounds how long a toggle on another device can leave the
/// pill stale while the chat stays open (docs/never-ask.md).
public let neverAskPillRefreshInterval: TimeInterval = 15

/// The pill shows only on a known on. Unknown — no fetch has
/// answered yet, or the engine does not list the mode — shows
/// nothing, never a guessed state.
public func neverAskPillVisible(_ neverAskOn: Bool?) -> Bool {
    neverAskOn == true
}

/// Whether a policy fetch is due: none has been attempted, or the
/// last attempt is at least `interval` old. A clock that moved
/// backwards makes the age negative, which is not due; the forced
/// refetches on appear and foreground still run.
public func neverAskRefreshDue(
    lastAttempt: Date?, now: Date, interval: TimeInterval
) -> Bool {
    guard let lastAttempt else { return true }
    return now.timeIntervalSince(lastAttempt) >= interval
}

/// The state after a refetch: the fetched mode when the engine
/// answered, the last known state when it did not (`fetched` nil).
/// A transient failure must not hide a pill that was showing, nor
/// invent one that was not.
public func neverAskStateAfterRefresh(current: Bool?, fetched: Bool?) -> Bool? {
    fetched ?? current
}
