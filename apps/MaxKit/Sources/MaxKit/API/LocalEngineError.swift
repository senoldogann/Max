import Foundation

/// The sentence the Mac app shows when a call to Max on this same Mac fails.
///
/// `ownerFacingErrorText(for:)` speaks to a phone ("make sure your Mac is
/// awake"); on the Mac itself the usual cause is that Max is still starting
/// or restarting: its token file is not written yet, loopback refuses the
/// connection, or the token rotated with a restart. Those read as one calm
/// sentence; every other failure keeps the shared owner-facing words.
///
/// The token file exists only on the Mac and in the Simulator, and so does
/// `LocalDeviceTokenError`: on a real iPhone nothing can throw it, and the
/// check for it is not compiled.
public func localEngineErrorText(for error: Error) -> String {
    #if os(macOS) || targetEnvironment(simulator)
        if error is LocalDeviceTokenError {
            return localEngineNotRunningText()
        }
    #endif
    guard error is URLError || error is MaxClientError else {
        return ownerFacingErrorText(for: error)
    }
    switch ownerFacingFailure(for: error) {
    case .macNotAnswering, .notPaired, .tailnetUnreachable, .deviceOffline:
        return localEngineNotRunningText()
    case .timedOut, .updateNeeded, .unreadableAnswer, .notFound, .busy, .engineFailed, .other:
        return ownerFacingErrorText(for: error)
    }
}

/// Max on this Mac is not answering yet; it starts again on its own.
public func localEngineNotRunningText() -> String {
    String(
        localized: "Max isn’t running right now. It starts again on its own; try again in a moment.",
        table: "Errors", bundle: .module
    )
}
