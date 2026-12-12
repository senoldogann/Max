import Foundation

/// What one failed load or write of the open chat means for the chat.
enum ChatLoadFailure: Equatable, Sendable {
    /// maxd answered 404 or 410: it no longer has this conversation,
    /// because another device deleted it. Never retried.
    case gone
    /// The request never reached a working maxd: a connection error, a
    /// time-out, the proxy's 502 or 504, or maxd's 503 while it stops.
    /// The next poll retries.
    case transient
    /// maxd answered 401: this device's token is no longer accepted.
    case unauthorized
    /// maxd answered 426: it speaks another API version.
    case updateNeeded
    /// Any other answer from maxd, or an answer that does not decode.
    /// Retrying is bounded by `ChatSession.reloadAttemptLimit`.
    case persistent
}

/// Sorts one failed chat load or write by what the chat does next.
func chatLoadFailure(for error: any Error) -> ChatLoadFailure {
    if isConnectionError(error) || isEngineStopping(error) {
        return .transient
    }
    guard let clientError = error as? MaxClientError else { return .persistent }
    switch clientError {
    case .http(404, _), .http(410, _):
        return .gone
    case .http(401, _):
        return .unauthorized
    case .http(426, _), .updateNeeded:
        return .updateNeeded
    default:
        return .persistent
    }
}

/// Whether maxd answered 503 because it is shutting down.
func isEngineStopping(_ error: Error) -> Bool {
    guard let clientError = error as? MaxClientError, case .http(503, _) = clientError else { return false }
    return true
}

/// Persistent reload failures in a row for one chat.
struct ChatReloadFailures: Equatable, Sendable {
    let conversationID: String
    let count: Int
}

/// The count after one more persistent failure of this chat's reload: one
/// more for the same chat, a fresh count of one for another chat.
func countingReloadFailure(
    _ previous: ChatReloadFailures?, conversationID: String
) -> ChatReloadFailures {
    guard let previous, previous.conversationID == conversationID else {
        return ChatReloadFailures(conversationID: conversationID, count: 1)
    }
    return ChatReloadFailures(conversationID: conversationID, count: previous.count + 1)
}

/// A one-time notice the chat shows once and the owner dismisses.
public enum ChatSessionNotice: Equatable, Sendable {
    /// The open chat was deleted on another device, so another chat opened.
    case chatDeletedElsewhere

    /// The sentence the notice shows, in the current locale.
    public var text: String {
        switch self {
        case .chatDeletedElsewhere:
            String(localized: "This chat was deleted on another device.", bundle: .module)
        }
    }
}
