import Foundation

private struct LocatedMessageRequest: Encodable {
    var text: String
    var location: TurnLocation
    var replyTo: ReplyToIn?

    enum CodingKeys: String, CodingKey {
        case text, location
        case replyTo = "reply_to"
    }
}

/// The location opt-in as the engine stores it (task 460): whether the
/// iPhone attaches its approximate location to each message it sends.
/// Off until the owner turns it on, on either app.
public struct TurnLocationSetting: Codable, Equatable, Sendable {
    public var enabled: Bool

    public init(enabled: Bool) {
        self.enabled = enabled
    }
}

/// The location opt-in routes of the engine contract: `GET` and
/// `PUT /v1/turn-location`. Behind the `turn_location` version feature,
/// listed in `guarded-routes.json`: each method takes the engine's
/// version answer and sends nothing unless it lists the feature.
extension MaxClient {

    /// The opt-in as maxd stored it. Throws `EngineCapabilityMissing`
    /// without a request when `engine` does not list `turn_location`.
    public func turnLocationSetting(engine: VersionOut) async throws -> TurnLocationSetting {
        try engine.require(.turnLocation)
        return try await perform(.get, path: "v1/turn-location")
    }

    /// Turns the opt-in on or off and returns it as maxd stored it, so
    /// the Mac controls what the iPhone attaches. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list `turn_location`.
    /// Sends one queued message with its approximate location (task
    /// 460), on the located route an older engine does not have.
    /// Throws `EngineCapabilityMissing` without a request when
    /// `engine` does not list `turn_location`.
    func sendLocatedMessage(
        conversationID: String, text: String, messageID: UUID,
        location: TurnLocation, replyTo: ReplyToIn?, engine: VersionOut
    ) async throws -> CreatedRun {
        try engine.require(.turnLocation)
        return try await perform(
            .put,
            path: "v1/conversations/\(conversationID)/located-messages/\(messageID.uuidString)",
            body: LocatedMessageRequest(text: text, location: location, replyTo: replyTo)
        )
    }

    public func setTurnLocation(
        enabled: Bool, engine: VersionOut
    ) async throws -> TurnLocationSetting {
        try engine.require(.turnLocation)
        return try await perform(
            .put, path: "v1/turn-location", body: TurnLocationSetting(enabled: enabled)
        )
    }
}
