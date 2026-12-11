import Foundation

/// The chat history saved on disk so the app can show it while maxd is unreachable.
///
/// The messages are the engine's own `MessageOut` values, so a cache read back
/// maps onto the transcript exactly as a live fetch does.
public struct ChatCache: Codable, Equatable, Sendable {
    /// The cache format version. A cache with another version does not decode.
    public static let currentVersion = 1

    public var version: Int
    public var conversationID: String
    public var messages: [MessageOut]
    public var savedAt: Date

    public init(version: Int, conversationID: String, messages: [MessageOut], savedAt: Date) {
        self.version = version
        self.conversationID = conversationID
        self.messages = messages
        self.savedAt = savedAt
    }

    enum CodingKeys: String, CodingKey {
        case version
        case conversationID = "conversation_id"
        case messages
        case savedAt = "saved_at"
    }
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
    return cached
}

/// The date as ISO 8601 with fractional seconds, as the engine writes it.
public func iso8601String(_ date: Date) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return formatter.string(from: date)
}
