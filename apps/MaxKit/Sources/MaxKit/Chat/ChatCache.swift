import Foundation

/// The chat history saved on disk so the app can show it while maxd is unreachable.
///
/// The messages are the engine's own `MessageOut` values, so a cache read back
/// maps onto the transcript exactly as a live fetch does.
public struct ChatCache: Codable, Equatable, Sendable {
    /// The cache format version. A cache with another version does not decode.
    public static let currentVersion = 1

    public var version: Int
    /// The pairing that wrote the cache, as `MaxClient.pendingChatScope()`
    /// names it, so another Mac's or an earlier pairing's chat is never
    /// shown. Nil in a cache written before caches were scoped; such a
    /// cache matches no pairing.
    public var scope: String?
    public var conversationID: String
    public var messages: [MessageOut]
    public var savedAt: Date

    public init(
        version: Int, scope: String?, conversationID: String, messages: [MessageOut], savedAt: Date
    ) {
        self.version = version
        self.scope = scope
        self.conversationID = conversationID
        self.messages = messages
        self.savedAt = savedAt
    }

    enum CodingKeys: String, CodingKey {
        case version
        case scope
        case conversationID = "conversation_id"
        case messages
        case savedAt = "saved_at"
    }
}

/// The cache a start may show for the pairing `scope`. A cache another
/// pairing wrote, or one written before caches were scoped, is no cache,
/// so the start shows only what this pairing's engine answers. A cache
/// that could not be read stays a failure: it shows no messages.
public func scopedChatCacheLoad(_ load: ChatCacheLoad, scope: String) -> ChatCacheLoad {
    guard case .cache(let cache) = load, cache.scope != scope else { return load }
    return .none
}

/// Why a cache did not decode.
public enum ChatCacheError: Error, Equatable {
    /// The cache was written by another format version.
    case versionMismatch(found: Int)
}

extension ChatCacheError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .versionMismatch(let found):
            return String(localized: "Chat cache version \(found) is not supported.", bundle: .module)
        }
    }
}

/// The cache as JSON. Dates are ISO 8601, as the engine writes them.
public func encodeChatCache(_ cache: ChatCache) throws -> Data {
    let encoder = JSONEncoder()
    encoder.dateEncodingStrategy = .iso8601
    return try encoder.encode(cache)
}

/// The cache from JSON. A version that does not match `ChatCache.currentVersion`
/// throws `ChatCacheError.versionMismatch` before any message decodes, so a stale
/// cache never decodes partially.
public func decodeChatCache(_ data: Data) throws -> ChatCache {
    let decoder = JSONDecoder()
    decoder.dateDecodingStrategy = .iso8601
    let probe = try decoder.decode(ChatCacheVersion.self, from: data)
    guard probe.version == ChatCache.currentVersion else {
        throw ChatCacheError.versionMismatch(found: probe.version)
    }
    return try decoder.decode(ChatCache.self, from: data)
}

/// The version field alone, read before the rest of the cache decodes.
private struct ChatCacheVersion: Decodable {
    var version: Int
}

/// The engine message for one transcript message, so a finished run can be cached.
///
/// Prefer the typed failure so a cache read can use the current locale. A display-only
/// caption has no engine code to translate; preserve it as already-formatted copy.
public func messageOut(from message: ChatMessage, conversationID: String) -> MessageOut {
    var cached = MessageOut(
        id: message.id.uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
        conversationID: conversationID,
        role: message.role == .owner ? "user" : "assistant",
        text: message.engineCopy?.rawText ?? message.text,
        createdAt: iso8601String(message.date),
        failure: message.failureSource ?? message.failure.map {
            MessageFailureOut(code: .cachedCaption, message: $0, errorDetail: nil)
        }
    )
    cached.textKind = message.engineCopy?.kind
    cached.runID = message.runID
    cached.runState = message.runState
    cached.kind = message.messageKind
    if let reply = message.reply {
        cached.replyTo = ReplyToOut(
            messageID: reply.targetID.map(engineMessageID) ?? "",
            itemID: nil, optionID: nil, cardURL: nil,
            author: reply.deleted ? nil : (reply.authorIsOwner ? "user" : "assistant"),
            snippet: reply.snippet,
            item: reply.itemTitle.map {
                ReplyToItemOut(title: $0, subtitle: "", price: "", imageID: nil, question: nil, optionLabel: nil)
            },
            deleted: reply.deleted
        )
    }
    return cached
}

/// The date as ISO 8601 with fractional seconds, as the engine writes it.
public func iso8601String(_ date: Date) -> String {
    iso8601UTCString(date)
}
