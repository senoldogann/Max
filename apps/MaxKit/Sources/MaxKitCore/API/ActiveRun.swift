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

    /// The state of one unfinished run, as `GET /v1/runs/active` names it.
    ///
    /// An unknown status from a newer engine decodes as `.unknown`
    /// instead of dropping the run from the list.
    public enum Status: OpenEnum {
        case queued, running
        case unknown(String)

        public init(rawValue: String) {
            switch rawValue {
            case "queued": self = .queued
            case "running": self = .running
            default: self = .unknown(rawValue)
            }
        }

        /// The wire value, so an unknown status round-trips unchanged.
        public var rawValue: String {
            switch self {
            case .queued: return "queued"
            case .running: return "running"
            case .unknown(let raw): return raw
            }
        }

        /// Whether the engine sent a status this build does not know yet.
        public var isUnknown: Bool {
            if case .unknown = self { return true }
            return false
        }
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
