import Foundation
import XCTest

/// The message-picture flow (task 623), shared by the Mac and iOS
/// suites: a chat whose message carries a picture shows the picture
/// as a tile above the bubble (task 903), a tap opens it large, and
/// the close button puts it
/// away. Asserted by accessibility identifier and state, never by
/// words.
///
/// The picture is seeded over the API before launch: an upload
/// claimed by the owner's message, the same stored attachment a
/// reply's drawn picture is. The scripted provider cannot run
/// `generate_image` (tools execute inside the real provider), and
/// the bubble draws both through the one shared view. Guarded by
/// `MAX_E2E_PICTURES=1`, because seeding consumes a scripted turn;
/// `run-ui-tests.sh` arranges that phase on a fresh maxd. Checks throw
/// through `check(_:_:)`, so the flow ends at its first failure (task 476).
enum MessagePictureFlow {

    @MainActor
    static func run() async throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_PICTURES"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_PICTURES is not 1; no picture-seeding maxd was arranged "
                + "(run-ui-tests.sh runs that phase; see apps/uitests/README.md)."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
        try await PictureSeed(dataDirectory: dataDirectory).seedChatWithPicture()

        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let composer = E2EHarness.composer(in: app)
        try check(composer.waitForExistence(timeout: 20), "composer did not appear")

        let picture = E2EHarness.element(E2EHarness.ID.messagePicture, in: app)
        try check(
            picture.waitForExistence(timeout: 20),
            "the bubble picture did not load; saw \(app.debugDescription)"
        )
        E2EHarness.activate(picture)

        let viewer = E2EHarness.element(E2EHarness.ID.pictureViewer, in: app)
        try check(viewer.waitForExistence(timeout: 10), "the large picture did not open")

        let close = E2EHarness.element(E2EHarness.ID.pictureClose, in: app)
        try check(close.waitForExistence(timeout: 5), "the viewer's close button is missing")
        try check(close.frame.width >= 44 && close.frame.height >= 44, "the viewer close target shrank")
        E2EHarness.activate(close)

        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: viewer
        )
        let closed = await XCTWaiter().fulfillment(of: [gone], timeout: 10)
        try checkEqual(closed, .completed, "the large picture did not close")
    }
}

/// Seeds one chat carrying a picture, over the local maxd's API with
/// the local device token, as `PolicyAPI` reads the policy: create
/// the conversation, upload a PNG, post the message that claims it,
/// and wait for the scripted reply so the transcript is settled
/// before the app opens it.
private struct PictureSeed {
    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case replyNeverArrived
    }

    /// A 1×1 transparent PNG; the bubble reserves its shape from the
    /// stored size, so the tap target is the bubble's, not a pixel's.
    private static let png = Data(
        base64Encoded:
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
    )!

    private let token: String

    init(dataDirectory: String) throws {
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func seedChatWithPicture() async throws {
        let conversation = try await request(
            "POST", "v1/conversations", json: ["title": "Picture"]
        )
        guard
            let conversationID =
                (try JSONSerialization.jsonObject(with: conversation) as? [String: Any])?["id"]
                as? String
        else {
            throw Failure.unexpectedStatus(200, "conversation answer carried no id")
        }

        let attachmentID = UUID().uuidString.lowercased()
        _ = try await request(
            "PUT", "v1/attachments/\(attachmentID)", body: Self.png,
            headers: [
                "Content-Type": "image/png",
                "X-Max-Conversation-Id": conversationID,
                "X-Max-Filename": "drawing.png",
            ]
        )
        _ = try await request(
            "POST", "v1/conversations/\(conversationID)/messages",
            json: ["text": "E2E picture", "attachment_ids": [attachmentID]]
        )
        try await awaitReply(conversationID: conversationID)
    }

    /// Polls the messages until the reply lands, so the app opens a
    /// settled transcript instead of racing the run.
    private func awaitReply(conversationID: String) async throws {
        let deadline = Date().addingTimeInterval(30)
        while Date() < deadline {
            let data = try await request(
                "GET", "v1/conversations/\(conversationID)/messages"
            )
            let rows = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] ?? []
            if rows.contains(where: { $0["role"] as? String == "assistant" }) {
                return
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        throw Failure.replyNeverArrived
    }

    private func request(
        _ method: String,
        _ path: String,
        json: [String: Any]? = nil,
        body: Data? = nil,
        headers: [String: String] = [:]
    ) async throws -> Data {
        var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent(path))
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        for (name, value) in headers {
            request.setValue(value, forHTTPHeaderField: name)
        }
        if let json {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: json)
        } else {
            request.httpBody = body
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw Failure.notHTTP
        }
        guard (200..<300).contains(http.statusCode) else {
            throw Failure.unexpectedStatus(
                http.statusCode, String(data: data, encoding: .utf8) ?? ""
            )
        }
        return data
    }
}
