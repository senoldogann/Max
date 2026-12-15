import Foundation
import XCTest

/// The local maxd's attachment routes over plain HTTP, authenticated with
/// the local device token the runner's data directory holds (the same file
/// `PolicyAPI` reads). The attachment UI tests seed a chat through the API
/// exactly as an app sends one (`docs/composer-attachments.md`): create the
/// conversation, `PUT` the image under a client-picked id, then `POST` the
/// message naming it. Seeding before launch makes the seeded chat the
/// newest one with messages, which is the chat the app reopens.
struct AttachmentAPI {
    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case badFixture
    }

    private let baseURL = E2EHarness.engineURL
    private let token: String

    @MainActor
    init() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `POST /v1/conversations`: a fresh chat for the seeded message.
    func createConversation() async throws -> String {
        let (data, response) = try await send(
            "v1/conversations", method: "POST", body: Data("{}".utf8),
            contentType: "application/json", headers: [:]
        )
        try check(response, data: data)
        return try JSONDecoder().decode(Conversation.self, from: data).id
    }

    /// `PUT /v1/attachments/{id}`: the fixture PNG under a fresh
    /// client-picked id, named for the conversation it belongs to.
    /// Returns the attachment id the message then claims.
    func uploadImage(conversationID: String) async throws -> String {
        guard let png = Data(base64Encoded: Self.pngBase64) else {
            throw Failure.badFixture
        }
        let attachmentID = UUID().uuidString.lowercased()
        let (data, response) = try await send(
            "v1/attachments/\(attachmentID)", method: "PUT", body: png,
            contentType: "image/png",
            headers: [
                "X-Max-Conversation-Id": conversationID,
                "X-Max-Filename": Self.encodedName("e2e-photo.png"),
            ]
        )
        try check(response, data: data)
        return attachmentID
    }

    /// `POST /v1/conversations/{id}/messages`: the owner message carrying
    /// the uploaded image. The scripted provider takes images and answers
    /// with the fixture's next turn, so the phase needs the chat fixture.
    func sendMessage(conversationID: String, attachmentID: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: [
            "text": "E2E fotoğrafı",
            "message_id": UUID().uuidString.lowercased(),
            "attachment_ids": [attachmentID],
        ])
        let (data, response) = try await send(
            "v1/conversations/\(conversationID)/messages", method: "POST",
            body: body, contentType: "application/json", headers: [:]
        )
        try check(response, data: data)
    }

    private struct Conversation: Decodable {
        let id: String
    }

    /// A 16x16 solid PNG: a real image the engine's sniff and size checks
    /// accept and the bubble can thumbnail, small enough to keep inline.
    private static let pngBase64 =
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAGUlEQVR4nGPQqzX6TwlmGDVg1IBRA4aLAQAIqtwQ"
        + "EpEPUQAAAABJRU5ErkJggg=="

    /// The name as `X-Max-Filename` carries it: percent-encoded UTF-8
    /// (the engine's `decode_header_name`).
    private static func encodedName(_ name: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return name.addingPercentEncoding(withAllowedCharacters: allowed) ?? name
    }

    private func send(
        _ path: String,
        method: String,
        body: Data?,
        contentType: String?,
        headers: [String: String]
    ) async throws -> (Data, HTTPURLResponse) {
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        // Protected device routes refuse a request without the API version (426).
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        for (field, value) in headers {
            request.setValue(value, forHTTPHeaderField: field)
        }
        if let body {
            request.httpBody = body
            if let contentType {
                request.setValue(contentType, forHTTPHeaderField: "Content-Type")
            }
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw Failure.notHTTP
        }
        return (data, http)
    }

    private func check(_ response: HTTPURLResponse, data: Data) throws {
        guard (200..<300).contains(response.statusCode) else {
            throw Failure.unexpectedStatus(
                response.statusCode, String(data: data, encoding: .utf8) ?? ""
            )
        }
    }
}
