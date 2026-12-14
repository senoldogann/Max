import Foundation

/// A display-safe snapshot from the additive Activity details read.
struct ActivityRunSteps: Decodable, Sendable {
    let state: ActivityState
    let steps: [ActivityRunStep]
    let truncated: Bool
}

struct ActivityRunStep: Decodable, Identifiable, Sendable {
    let id: Int
    let kind: ActivityRunStepKind
    let time: Date

    private enum CodingKeys: String, CodingKey {
        case id, kind, time
    }

    init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        id = try fields.decode(Int.self, forKey: .id)
        kind = try fields.decode(ActivityRunStepKind.self, forKey: .kind)
        time = try isoDate(fields.decode(String.self, forKey: .time))
    }
}

/// Unknown values never become labels or otherwise reach the UI verbatim.
enum ActivityRunStepKind: String, Decodable, Sendable {
    case webSearch = "web_search"
    case browserNavigation = "browser_navigation"
    case browserAction = "browser_action"
    case macAction = "mac_action"
    case memorySearch = "memory_search"
    case memoryEdit = "memory_edit"
    case approvalRequested = "approval_requested"
    case approvalResolved = "approval_resolved"
    case unknown

    init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: value) ?? .unknown
    }
}

extension MaxClient {
    func runSteps(id: String) async throws -> ActivityRunSteps {
        try await perform(.get, path: "v1/runs/\(id)/steps")
    }
}
