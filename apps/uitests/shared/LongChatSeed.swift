import Foundation

/// Seeds one long chat over the local maxd's API with the local device
/// token, as an app sends: create the conversation, then post the owner's
/// messages one at a time, each waiting for its scripted reply, so the
/// transcript holds `turns * 2` settled messages before the app opens it
/// (task 881). The newest chat with messages is the one the app reopens.
struct LongChatSeed {
    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case noConversationID
        case replyNeverArrived(Int)
    }

    private let token: String

    init(dataDirectory: String) throws {
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Posts `turns` owner messages, every third one a long paragraph, and
    /// returns the conversation id once all replies are stored.
    func seed(turns: Int) async throws -> String {
        let created = try await request("POST", "v1/conversations", json: ["title": "Long chat"])
        guard
            let conversationID =
                (try JSONSerialization.jsonObject(with: created) as? [String: Any])?["id"] as? String
        else { throw Failure.noConversationID }
        for turn in 0..<turns {
            let text = turn % 3 == 0 ? Self.longText(turn) : "Seed message \(turn)"
            _ = try await request(
                "POST", "v1/conversations/\(conversationID)/messages",
                json: ["text": text, "message_id": UUID().uuidString.lowercased()]
            )
            try await awaitMessages(conversationID: conversationID, count: (turn + 1) * 2)
        }
        return conversationID
    }

    /// The number of stored messages in the conversation.
    func messageCount(conversationID: String) async throws -> Int {
        let data = try await request("GET", "v1/conversations/\(conversationID)/messages")
        return (try JSONSerialization.jsonObject(with: data) as? [[String: Any]] ?? []).count
    }

    /// Polls until the conversation stores `count` messages.
    func awaitMessages(conversationID: String, count: Int) async throws {
        let deadline = Date().addingTimeInterval(30)
        while Date() < deadline {
            if try await messageCount(conversationID: conversationID) >= count {
                return
            }
            try await Task.sleep(for: .milliseconds(100))
        }
        throw Failure.replyNeverArrived(count)
    }

    private static func longText(_ turn: Int) -> String {
        Array(repeating: "Seed paragraph \(turn) asks a longer question about the plan.", count: 6)
            .joined(separator: " ")
    }

    private func request(_ method: String, _ path: String, json: [String: Any]? = nil) async throws -> Data {
        var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent(path))
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        if let json {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: json)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw Failure.notHTTP }
        guard (200..<300).contains(http.statusCode) else {
            throw Failure.unexpectedStatus(http.statusCode, String(data: data, encoding: .utf8) ?? "")
        }
        return data
    }
}
