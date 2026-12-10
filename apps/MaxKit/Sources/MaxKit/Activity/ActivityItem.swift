import Foundation

/// What Max did, as `GET /v1/activity` names it. Mirrors the engine's `ActivityKind`.
public enum ActivityKind: String, Codable, CaseIterable, Sendable {
    case chat
    case scheduled
    case interrupted
    case failed
}

/// The glyph the engine gives an activity item. Mirrors the engine's `ActivityIcon`.
public enum ActivityIcon: String, Codable, CaseIterable, Sendable {
    case chat
    case clock
    case alert
}

/// Why an activity row could not be read.
public enum ActivityMappingError: Error, Equatable {
    case unknownKind(String)
    case unknownIcon(String)
    case invalidDate(String)
}

extension ActivityMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unknownKind(let kind):
            return String(localized: "the activity feed returned an unknown kind: \(kind)", bundle: .module)
        case .unknownIcon(let icon):
            return String(localized: "the activity feed returned an unknown icon: \(icon)", bundle: .module)
        case .invalidDate(let time):
            return String(localized: "the activity feed returned an invalid time: \(time)", bundle: .module)
        }
    }
}

/// One activity timeline row: what Max did in one finished run.
///
/// Mirrors the engine's `ActivityItemOut` exactly. The wire names are snake case,
/// and a kind or icon this app does not know fails decoding with
/// `ActivityMappingError` instead of falling back to a guess. `approvalID`
/// names the approval a waiting run asked for, so the row can open it; every
/// other row carries nil, and an older maxd sends no key at all.
public struct ActivityItem: Identifiable, Equatable, Sendable {
    public var id: String
    public var conversationID: String
    public var kind: ActivityKind
    public var title: String
    public var detail: String
    public var icon: ActivityIcon
    public var time: Date
    public var approvalID: String?

    public init(
        id: String,
        conversationID: String,
        kind: ActivityKind,
        title: String,
        detail: String,
        icon: ActivityIcon,
        time: Date,
        approvalID: String?
    ) {
        self.id = id
        self.conversationID = conversationID
        self.kind = kind
        self.title = title
        self.detail = detail
        self.icon = icon
        self.time = time
        self.approvalID = approvalID
    }

    enum CodingKeys: String, CodingKey {
        case id
        case conversationID = "conversation_id"
        case kind
        case title
        case detail
        case icon
        case time
        case approvalID = "approval_id"
    }
}

extension ActivityItem: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawKind = try container.decode(String.self, forKey: .kind)
        guard let kind = ActivityKind(rawValue: rawKind) else {
            throw ActivityMappingError.unknownKind(rawKind)
        }
        let rawIcon = try container.decode(String.self, forKey: .icon)
        guard let icon = ActivityIcon(rawValue: rawIcon) else {
            throw ActivityMappingError.unknownIcon(rawIcon)
        }
        let rawTime = try container.decode(String.self, forKey: .time)
        let time: Date
        do {
            time = try isoDate(rawTime)
        } catch {
            throw ActivityMappingError.invalidDate(rawTime)
        }
        self.init(
            id: try container.decode(String.self, forKey: .id),
            conversationID: try container.decode(String.self, forKey: .conversationID),
            kind: kind,
            title: try container.decode(String.self, forKey: .title),
            detail: try container.decode(String.self, forKey: .detail),
            icon: icon,
            time: time,
            approvalID: try container.decodeIfPresent(String.self, forKey: .approvalID)
        )
    }
}
