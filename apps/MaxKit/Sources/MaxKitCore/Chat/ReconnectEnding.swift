import Foundation

/// Whether a finished reconnect attempt makes a queued trigger stale
/// (task 433, M95): the root became unavailable, or started leaving the
/// pairing, so the queued trigger must not run into a session the app
/// has given up on.
///
/// The adapter reads both inputs only after the attempt's last await
/// and feeds the result straight into the machine's finish event, with
/// no await in between; deciding from state read before that await is
/// the bug this names.
public func reconnectEndedUnavailable(
    isUnavailable: Bool,
    isLeavingPairing: Bool
) -> Bool {
    isUnavailable || isLeavingPairing
}
