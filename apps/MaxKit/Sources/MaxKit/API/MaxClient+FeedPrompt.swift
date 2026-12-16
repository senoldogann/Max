import Foundation

/// The owner's stored feed prompt, as `GET /v1/feed/prompt` answers it.
/// A nil prompt means none is stored yet.
public struct FeedPrompt: Decodable, Equatable, Sendable {
    public var prompt: String?
    public var updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case prompt
        case updatedAt = "updated_at"
    }
}

private struct FeedPromptRequest: Encodable {
    let prompt: String?

    enum CodingKeys: String, CodingKey { case prompt }

    // A nil prompt clears the stored one, so the key is sent as null
    // rather than dropped.
    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(prompt, forKey: .prompt)
    }
}

extension MaxClient {
    /// The stored feed prompt. Behind `feed_generate` (task 659),
    /// listed in `guarded-routes.json`: throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list it.
    public func feedPrompt(engine: VersionOut) async throws -> FeedPrompt {
        try engine.require(.feedGenerate)
        return try await perform(.get, path: "v1/feed/prompt")
    }

    /// Stores the feed prompt; nil clears it. Guarded as above.
    public func setFeedPrompt(_ prompt: String?, engine: VersionOut) async throws -> FeedPrompt {
        try engine.require(.feedGenerate)
        return try await perform(
            .put, path: "v1/feed/prompt", body: FeedPromptRequest(prompt: prompt)
        )
    }

    /// Starts a feed generation run from the stored prompt and returns
    /// its id. Guarded as above; the engine refuses with 409 when no
    /// prompt is stored or a generation is already running.
    public func generateFeedPost(engine: VersionOut) async throws -> String {
        try engine.require(.feedGenerate)
        let created: CreatedRun = try await perform(.post, path: "v1/feed/generate", query: [])
        return created.runID
    }
}
