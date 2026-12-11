import Foundation

/// One run that has not finished yet, as `GET /v1/runs/active` names it.
///
/// Mirrors the engine's `ActiveRunOut`. `created_at` stays the engine's ISO
/// string: the menu bar only counts runs, so it does not parse the date.
public struct ActiveRun: Identifiable, Equatable, Sendable, Decodable {
    public var id: String
    public var conversationID: String
    public var scheduleID: String?
    public var createdAt: String
    public var status: Status?

    public enum Status: String, Decodable, Equatable, Sendable {
        case queued, running
    }

    public init(id: String, conversationID: String, scheduleID: String?, createdAt: String) {
        self.id = id
        self.conversationID = conversationID
        self.scheduleID = scheduleID
        self.createdAt = createdAt
    }

    enum CodingKeys: String, CodingKey {
        case id
        case conversationID = "conversation_id"
        case scheduleID = "schedule_id"
        case createdAt = "created_at"
        case status
    }
}
