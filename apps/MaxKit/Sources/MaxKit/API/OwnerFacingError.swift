import Foundation

/// What one failure means to the owner, as a kind the screens word the same way.
///
/// The engine's status codes, decoder messages and system network errors are
/// for the logs. A screen shows only what happened and what the owner can do
/// about it, so every load and save failure is first sorted into one of these.
public enum OwnerFacingFailure: Equatable, Sendable {
    /// The Mac did not answer: maxd is stopped or restarting, or the proxy in
    /// front of it (Tailscale serve) answered 502, 503 or 504 for it.
    case macNotAnswering
    /// This device is offline.
    case deviceOffline
    /// The Mac's tailnet address does not resolve, so Tailscale is off here.
    case tailnetUnreachable
    /// The Mac took too long to answer.
    case timedOut
    /// The engine no longer accepts this device's token.
    case notPaired
    /// The engine and this app speak different API versions.
    case updateNeeded
    /// The engine answered in a shape this build cannot read.
    case unreadableAnswer
    /// The thing asked for is gone on the Mac.
    case notFound
    /// The engine is busy and asked to come back later.
    case busy
    /// The engine failed on its side.
    case engineFailed
    /// Anything else; the owner sees a general sentence, the log keeps the detail.
    case other
}

/// Sorts an error from a MaxClient call into what it means to the owner.
public func ownerFacingFailure(for error: Error) -> OwnerFacingFailure {
    if let urlError = error as? URLError {
        return ownerFacingFailure(forURLError: urlError.code)
    }
    guard let clientError = error as? MaxClientError else { return .other }
    switch clientError {
    case .http(let statusCode, _):
        return ownerFacingFailure(forStatus: statusCode)
    case .deviceTokenRejected:
        return .notPaired
    case .updateNeeded:
        return .updateNeeded
    case .tailnetUnreachable:
        return .tailnetUnreachable
    case .invalidResponse, .decodingFailed:
        return .unreadableAnswer
    case .streamEndedEarly:
        return .macNotAnswering
    case .invalidURL:
        return .notPaired
    case .policy:
        return .other
    }
}

/// The meaning of one HTTP status from maxd or the proxy in front of it.
public func ownerFacingFailure(forStatus statusCode: Int) -> OwnerFacingFailure {
    switch statusCode {
    case 404, 410: return .notFound
    case 426: return .updateNeeded
    case 408, 429: return .busy
    case 502, 503, 504: return .macNotAnswering
    case 500...599: return .engineFailed
    default: return .other
    }
}

/// The meaning of one system network error.
public func ownerFacingFailure(forURLError code: URLError.Code) -> OwnerFacingFailure {
    switch code {
    case .notConnectedToInternet, .dataNotAllowed, .internationalRoamingOff:
        return .deviceOffline
    case .timedOut:
        return .timedOut
    case .cannotFindHost, .dnsLookupFailed:
        return .tailnetUnreachable
    default:
        return .macNotAnswering
    }
}

/// The sentence a screen shows for an error: what happened and what to do.
///
/// Never the status code, the response body or a decoder message; those go
/// to the diagnostics log where the caller already records the error.
///
/// Errors that are neither a `MaxClientError` nor a `URLError` are this
/// app's own typed errors, already worded for the owner, so their own
/// description stands. Policy refusals keep the engine's readable reason.
public func ownerFacingErrorText(for error: Error) -> String {
    guard error is URLError || error is MaxClientError else {
        return error.localizedDescription
    }
    if let clientError = error as? MaxClientError, case .policy = clientError {
        return clientError.errorDescription ?? ownerFacingText(for: .other)
    }
    if let clientError = error as? MaxClientError,
        case .updateNeeded(let body) = clientError
    {
        // The kind alone cannot name the side; the 426 body can, and an
        // old engine must ask for a Mac update, not an app update.
        return updateNeededMessage(
            side: updateNeededSide(body: body, client: .current)
        )
    }
    return ownerFacingText(for: ownerFacingFailure(for: error))
}

/// The owner's words for one kind of failure, in the current locale.
public func ownerFacingText(for failure: OwnerFacingFailure) -> String {
    switch failure {
    case .macNotAnswering:
        return String(
            localized: "Max on your Mac isn't answering. Make sure your Mac is awake and Max is running, then try again.",
            table: "Errors", bundle: .module
        )
    case .deviceOffline:
        return String(
            localized: "This device is offline. Connect to the internet, then try again.",
            table: "Errors", bundle: .module
        )
    case .tailnetUnreachable:
        return TailnetUnreachableCopy.body
    case .timedOut:
        return String(
            localized: "Your Mac took too long to answer. Try again.",
            table: "Errors", bundle: .module
        )
    case .notPaired:
        return String(
            localized: "Max on your Mac no longer accepts this device. Pair it again.",
            table: "Errors", bundle: .module
        )
    case .updateNeeded:
        // No body here to name the side from, so this app is the
        // fallback; `ownerFacingErrorText(for:)` reads the 426 body.
        return updateNeededMessage(side: .app)
    case .unreadableAnswer:
        return String(
            localized: "Max on your Mac sent an answer this app can't read. Update Max on both devices.",
            table: "Errors", bundle: .module
        )
    case .notFound:
        return String(
            localized: "This is no longer on your Mac.",
            table: "Errors", bundle: .module
        )
    case .busy:
        return String(
            localized: "Max is busy right now. Try again in a moment.",
            table: "Errors", bundle: .module
        )
    case .engineFailed:
        return String(
            localized: "Max ran into a problem on your Mac. Try again, and report it if it keeps happening.",
            table: "Errors", bundle: .module
        )
    case .other:
        return String(
            localized: "Something went wrong. Try again.",
            table: "Errors", bundle: .module
        )
    }
}
