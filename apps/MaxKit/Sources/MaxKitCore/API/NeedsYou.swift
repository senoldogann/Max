import Foundation

/// What waits on the owner, as `GET /v1/needs-you` names it (task 334).
///
/// The engine lists three kinds today. A newer engine may add a fourth;
/// the list decoder drops a row of an unknown kind instead of failing the
/// whole answer, so the rows this build knows still show.
public enum NeedsYouItemKind: String, Codable, Hashable, Sendable {
    case approval
    case question
    case blocked
}

/// One row of the Needs you list: the approval, question or blocked run
/// that waits, with the owner-facing `title` shown under the kind's own
/// sentence and `since`, the ISO 8601 UTC instant it started waiting.
public struct NeedsYouItem: Codable, Hashable, Identifiable, Sendable {
    public let id: String
    public let kind: NeedsYouItemKind
    public let runID: String
    public let conversationID: String
    public let title: String
    public let since: String

    public init(
        id: String, kind: NeedsYouItemKind, runID: String, conversationID: String,
        title: String, since: String
    ) {
        self.id = id
        self.kind = kind
        self.runID = runID
        self.conversationID = conversationID
        self.title = title
        self.since = since
    }

    enum CodingKeys: String, CodingKey {
        case id
        case kind
        case runID = "run_id"
        case conversationID = "conversation_id"
        case title
        case since
    }
}

/// The Needs you list, oldest first, and its length, which is also the app
/// badge count.
///
/// `count` is always the engine's own count. When the engine sends a row
/// of a kind this build does not know, that row is dropped from `items`
/// and `count` stays as sent, so callers show the engine's badge number
/// and list the rows they can name.
public struct NeedsYouList: Codable, Equatable, Sendable {
    public let count: Int
    public let items: [NeedsYouItem]

    public init(count: Int, items: [NeedsYouItem]) {
        self.count = count
        self.items = items
    }

    enum CodingKeys: String, CodingKey {
        case count
        case items
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        count = try container.decode(Int.self, forKey: .count)
        let rows = try container.decode([WireNeedsYouRow].self, forKey: .items)
        items = rows.compactMap(\.item)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(count, forKey: .count)
        try container.encode(items, forKey: .items)
    }
}

/// One wire row with the kind kept as its raw string, so an unknown kind
/// is dropped by the mapper below rather than failing the decode.
private struct WireNeedsYouRow: Decodable {
    let id: String
    let kind: String
    let runID: String
    let conversationID: String
    let title: String
    let since: String

    enum CodingKeys: String, CodingKey {
        case id
        case kind
        case runID = "run_id"
        case conversationID = "conversation_id"
        case title
        case since
    }

    var item: NeedsYouItem? {
        guard let kind = NeedsYouItemKind(rawValue: kind) else { return nil }
        return NeedsYouItem(
            id: id, kind: kind, runID: runID, conversationID: conversationID,
            title: title, since: since
        )
    }
}
