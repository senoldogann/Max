import Foundation

/// What one failed load or write of the open chat means for the chat.
enum ChatLoadFailure: Equatable, Sendable {
    /// maxd itself answered that it has no such conversation (404 with
    /// `conversationNotFoundDetail`): another device deleted it. Never
    /// retried.
    case gone
    /// The request never reached a working maxd: a connection error, a
    /// time-out, the proxy's 502 or 504, or maxd's 503 while it stops.
    /// The next poll retries.
    case transient
    /// maxd answered 401: this device's token is no longer accepted.
    case unauthorized
    /// maxd answered 426: it speaks another API version, and the side
    /// the 426 body names must update.
    case updateNeeded(UpdateSide)
    /// Any other answer, any other 404 included (a route an older engine
    /// does not have, or a proxy's), or an answer that does not decode.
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
    case .http(404, let body):
        return isConversationNotFound(body) ? .gone : .persistent
    case .deviceTokenRejected:
        return .unauthorized
    case .http(426, let body), .updateNeeded(let body):
        return .updateNeeded(updateNeededSide(body: body, client: .current))
    default:
        return .persistent
    }
}

/// The `detail` maxd answers with its 404 for a conversation it does not
/// have: `engine/src/maxd/api/conversations.py` (the conversation read,
/// rename, delete and messages read) and `engine/src/maxd/api/routes.py`
/// (`_admit_message`, for a send). Pinned on the engine side by
/// `tests/integration/test_conversation_not_found_contract.py`.
let conversationNotFoundDetail = "conversation not found"

/// Whether a 404's body is maxd's own answer for a missing conversation.
func isConversationNotFound(_ body: String) -> Bool {
    struct Legacy: Decodable { let detail: String }
    struct Typed: Decodable {
        struct Detail: Decodable { let code: String }
        let detail: Detail
    }
    let decoder = JSONDecoder()
    let data = Data(body.utf8)
    if let answer = try? decoder.decode(Legacy.self, from: data) {
        return answer.detail == conversationNotFoundDetail
    }
    return (try? decoder.decode(Typed.self, from: data))?.detail.code == "conversation_not_found"
}

/// Whether the answer was a 404 of any kind: from maxd, with any detail,
/// or from something in front of it. Only where a 404 leads to a load that
/// confirms the deletion with maxd's own answer; see `leaveChatIfGone`.
func isNotFoundAnswer(_ error: any Error) -> Bool {
    guard let clientError = error as? MaxClientError, case .http(404, _) = clientError else { return false }
    return true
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
    /// The same, and what the owner had not sent yet in that chat is back
    /// in the message field of a new chat.
    case chatDeletedElsewhereWithUnsentText
    /// A chat that was not open, but still had unsent text, was deleted on
    /// another device; the text is in the message field of a new chat.
    case writtenChatDeletedElsewhere

    /// The sentence the notice shows, in the current locale.
    public var text: String {
        switch self {
        case .chatDeletedElsewhere:
            String(localized: "This chat was deleted on another device.", table: "Chat", bundle: .module)
        case .chatDeletedElsewhereWithUnsentText:
            String(
                localized: "This chat was deleted on another device. Your unsent text is in the message field.", table: "Chat",
                bundle: .module
            )
        case .writtenChatDeletedElsewhere:
            String(
                localized: "A chat you wrote in was deleted on another device. Your unsent text is in this new chat’s message field.", table: "Chat",
                bundle: .module
            )
        }
    }
}
