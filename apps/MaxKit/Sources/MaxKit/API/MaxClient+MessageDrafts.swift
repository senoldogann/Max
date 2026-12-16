import Foundation

/// A message draft's state after an owner action (task 866).
public enum MessageDraftStatus: OpenEnum {
    case pending, sent, discarded
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "pending": self = .pending
        case "sent": self = .sent
        case "discarded": self = .discarded
        default: self = .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .pending: return "pending"
        case .sent: return "sent"
        case .discarded: return "discarded"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One message draft card action's answer: `MessageDraftOut`.
public struct MessageDraftOut: Codable, Equatable, Sendable {
    public var id: String
    public var to: String
    public var text: String
    public var status: MessageDraftStatus
    /// Opaque revision of the recipient, full text and update stamp; nil
    /// only when an older engine's answer predates task 924.
    public var revision: String?

    public init(
        id: String, to: String, text: String, status: MessageDraftStatus,
        revision: String? = nil
    ) {
        self.id = id
        self.to = to
        self.text = text
        self.status = status
        self.revision = revision
    }
}

private struct MessageDraftEditBody: Encodable {
    let text: String
}

struct MessageDraftSendBody: Encodable {
    let revision: String
}

/// Whether a failed draft action is the engine's typed changed-draft refusal.
func isDraftChanged(_ error: Error) -> Bool {
    struct Envelope: Decodable {
        struct Detail: Decodable {
            let code: String
        }
        let detail: Detail
    }
    guard let clientError = error as? MaxClientError,
        case .http(let statusCode, let body) = clientError, statusCode == 409,
        let envelope = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8)),
        envelope.detail.code == "draft_changed"
    else { return false }
    return true
}

extension MaxClient {
    /// The draft's current full text, recipient, status and revision before
    /// the card offers Send or opens Edit. Guarded by `message_drafts`.
    public func messageDraft(id: String, engine: VersionOut) async throws -> MessageDraftOut {
        try engine.require(.messageDrafts)
        return try await perform(.get, path: "v1/message-drafts/\(id)")
    }

    /// Sends a pending message draft through the gated `messages_send`
    /// path; the card tap is the approval of the reviewed revision.
    /// Guarded by `message_drafts`.
    public func sendMessageDraft(
        id: String, revision: String, engine: VersionOut
    ) async throws -> MessageDraftOut {
        try engine.require(.messageDrafts)
        return try await perform(
            .post, path: "v1/message-drafts/\(id)/send", body: MessageDraftSendBody(revision: revision)
        )
    }

    /// Changes a pending draft's text. Guarded by `message_drafts`.
    public func editMessageDraft(
        id: String, text: String, engine: VersionOut
    ) async throws -> MessageDraftOut {
        try engine.require(.messageDrafts)
        return try await perform(
            .put, path: "v1/message-drafts/\(id)", body: MessageDraftEditBody(text: text)
        )
    }

    /// Closes a pending draft without sending it. Guarded by `message_drafts`.
    public func discardMessageDraft(id: String, engine: VersionOut) async throws -> MessageDraftOut {
        try engine.require(.messageDrafts)
        return try await perform(.delete, path: "v1/message-drafts/\(id)")
    }
}
