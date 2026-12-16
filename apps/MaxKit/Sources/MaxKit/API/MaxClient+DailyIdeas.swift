import Foundation

public struct DailyIdeaNotificationSettings: Decodable, Sendable {
    public let enabled: Bool?
}

private struct DailyIdeaNotificationRequest: Encodable {
    let enabled: Bool
}

extension MaxClient {
    public func dailyIdeaNotifications(engine: VersionOut) async throws -> DailyIdeaNotificationSettings {
        try engine.require(.dailyIdeaNotifications)
        return try await perform(.get, path: "v1/settings/daily-ideas")
    }

    public func setDailyIdeaNotifications(_ enabled: Bool, engine: VersionOut) async throws {
        try engine.require(.dailyIdeaNotifications)
        try await performVoid(
            .put, path: "v1/settings/daily-ideas", body: DailyIdeaNotificationRequest(enabled: enabled)
        )
    }
}
