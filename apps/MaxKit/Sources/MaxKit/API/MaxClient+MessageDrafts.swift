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

    public init(id: String, to: String, text: String, status: MessageDraftStatus) {
        self.id = id
        self.to = to
        self.text = text
        self.status = status
    }
}

private struct MessageDraftEditBody: Encodable {
    let text: String
}

extension MaxClient {
    /// Sends a pending message draft through the gated `messages_send`
    /// path; the card tap is the approval. Guarded by `message_drafts`.
    public func sendMessageDraft(id: String, engine: VersionOut) async throws -> MessageDraftOut {
        try engine.require(.messageDrafts)
        return try await perform(.post, path: "v1/message-drafts/\(id)/send")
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
