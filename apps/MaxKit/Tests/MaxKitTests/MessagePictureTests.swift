import Foundation
import Synchronization
import XCTest
@testable import MaxKit

/// A reply's drawn pictures (task 623): the message attachments the
/// engine lists, decoded open and optional, mapped onto the bubble,
/// and fetched by id. The fixture is the wire shape both sides
/// parse: the engine test validates the same file against its
/// `MessageOut`, so the shapes cannot drift apart.
final class MessagePictureTests: XCTestCase {

    private func fixtureMessages() throws -> [MessageOut] {
        let fixture = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("Fixtures/messages-with-pictures.json")
        return try JSONDecoder().decode([MessageOut].self, from: Data(contentsOf: fixture))
    }

    func testFixtureDecodesTheDrawnPicture() throws {
        let messages = try fixtureMessages()
        XCTAssertEqual(messages.count, 3)

        let drawn = try XCTUnwrap(messages[0].attachments.first)
        XCTAssertEqual(drawn.id, "123e4567-e89b-42d3-a456-426614174000")
        XCTAssertEqual(drawn.kind, .image)
        XCTAssertEqual(drawn.name, "drawing.png")
        XCTAssertEqual(drawn.byteSize, 48213)
        XCTAssertEqual(drawn.width, 1024)
        XCTAssertEqual(drawn.height, 768)

        // A message from an engine before attachments omits the
        // field; it decodes with none, as its text alone.
        XCTAssertEqual(messages[2].attachments, [])
    }

    func testOnlyImagesBecomePictures() throws {
        let messages = try chatMessages(from: fixtureMessages())

        XCTAssertEqual(messages[0].pictures.map(\.id), ["123e4567-e89b-42d3-a456-426614174000"])
        XCTAssertEqual(messages[0].pictures.first?.aspectRatio, 1024.0 / 768.0)

        // A reply with no text is its picture alone; the PDF and the
        // text file beside it stay off the bubble.
        XCTAssertEqual(messages[1].text, "")
        XCTAssertEqual(messages[1].pictures.map(\.name), ["drawing.png"])

        XCTAssertTrue(messages[2].pictures.isEmpty)
    }

    /// A kind a newer engine adds decodes as unknown and is skipped,
    /// never failing the transcript that carries it.
    func testAnUnknownAttachmentKindStillShowsTheMessage() throws {
        let stored = try JSONDecoder().decode(
            [MessageOut].self,
            from: Data("""
                [{"id":"4e1e9d99f1fe4f4bb4885f195cbccf36","conversation_id":"c1",
                  "role":"assistant","text":"Look.","created_at":"2026-12-15T00:01:00Z",
                  "failure":null,
                  "attachments":[{"id":"a1","kind":"hologram","name":"scene.holo",
                    "byte_size":10,"width":null,"height":null}]}]
                """.utf8)
        )
        XCTAssertEqual(stored[0].attachments.first?.kind, .unknown("hologram"))
        XCTAssertTrue(stored[0].attachments.first?.kind.isUnknown == true)

        let message = try chatMessage(from: stored[0])
        XCTAssertEqual(message.text, "Look.")
        XCTAssertTrue(message.pictures.isEmpty)

        // The unknown kind encodes back as itself, so a chat cache
        // round trip keeps it for a newer build.
        let encoded = try JSONEncoder().encode(stored[0])
        let again = try JSONDecoder().decode(MessageOut.self, from: encoded)
        XCTAssertEqual(again.attachments.first?.kind, .unknown("hologram"))
    }

    func testTheAttachmentsFeatureIsReadFromTheVersionAnswer() throws {
        let with = try JSONDecoder().decode(
            VersionOut.self,
            from: Data("""
                {"api_version":3,"engine_version":"0.1.0","engine_build":null,
                 "chat_queue":true,"features":["attachments"]}
                """.utf8)
        )
        XCTAssertTrue(with.supports(.attachments))

        let without = try JSONDecoder().decode(
            VersionOut.self,
            from: Data("""
                {"api_version":3,"engine_version":"0.1.0","engine_build":null,
                 "chat_queue":true,"features":[]}
                """.utf8)
        )
        XCTAssertFalse(without.supports(.attachments))
    }

    func testPictureSizingKeepsTheShapeWithinItsBox() {
        // Landscape: the width bound decides.
        var size = chatPictureSize(aspectRatio: 4.0 / 3.0, maxWidth: 280, maxHeight: 340)
        XCTAssertEqual(size.width, 280, accuracy: 0.001)
        XCTAssertEqual(size.height, 210, accuracy: 0.001)

        // Portrait: the height bound decides.
        size = chatPictureSize(aspectRatio: 0.5, maxWidth: 280, maxHeight: 340)
        XCTAssertEqual(size.width, 170, accuracy: 0.001)
        XCTAssertEqual(size.height, 340, accuracy: 0.001)

        // No usable size from the engine: square, never a hole.
        let picture = ChatPicture(id: "a1", name: "drawing.png", width: nil, height: nil)
        XCTAssertEqual(picture.aspectRatio, 1)
    }

    /// The loader's arrival redraws the bubble: a placeholder painted
    /// before the version check must not compare equal to the same
    /// bubble with a loader, or the picture would never load.
    func testABubbleWithALoaderDiffersFromOneWithout() {
        var message = ChatMessage(
            id: UUID(), role: .assistant, text: "", date: .now, failure: nil
        )
        message.pictures = [ChatPicture(id: "a1", name: "drawing.png", width: 8, height: 8)]
        let placeholder = MessageBubble(message)
        let loading = MessageBubble(message, pictureLoader: { _ in Data() })
        XCTAssertNotEqual(placeholder, loading)
        XCTAssertEqual(loading, MessageBubble(message, pictureLoader: { _ in Data([1]) }))
    }

    /// The bytes come from the attachment route, authenticated like
    /// every protected call.
    func testAttachmentDataReadsTheAttachmentRoute() async throws {
        let (client, host) = PictureEngine.makeClient()
        defer { PictureEngine.release(host: host) }

        let data = try await client.attachmentData(id: "123e4567-e89b-42d3-a456-426614174000")
        XCTAssertEqual(data, PictureEngine.png)
        XCTAssertEqual(
            PictureEngine.requests(host: host),
            ["GET /v1/attachments/123e4567-e89b-42d3-a456-426614174000"]
        )
        XCTAssertEqual(PictureEngine.authorizations(host: host), ["Bearer test-token"])
    }
}

/// An engine that answers the attachment route with a fixed PNG and
/// records what it was asked, one host per client.
final class PictureEngine: URLProtocol {
    /// A 1×1 transparent PNG.
    static let png = Data(
        base64Encoded:
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
    )!

    private static let records = Mutex<[String: [String]]>([:])
    private static let tokens = Mutex<[String: [String]]>([:])

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let key = "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")"
        let host = request.url?.host() ?? ""
        Self.records.withLock { $0[host, default: []].append(key) }
        let authorization = request.value(forHTTPHeaderField: "Authorization") ?? ""
        Self.tokens.withLock { $0[host, default: []].append(authorization) }
        guard
            let url = request.url,
            let response = HTTPURLResponse(
                url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "image/png"]
            )
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Self.png)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    static func makeClient() -> (client: MaxClient, host: String) {
        let host = "picture-\(UUID().uuidString.lowercased()).test"
        records.withLock { $0[host] = [] }
        tokens.withLock { $0[host] = [] }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PictureEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        return (client, host)
    }

    static func requests(host: String) -> [String] {
        records.withLock { $0[host] ?? [] }
    }

    static func authorizations(host: String) -> [String] {
        tokens.withLock { $0[host] ?? [] }
    }

    static func release(host: String) {
        records.withLock { $0[host] = nil }
        tokens.withLock { $0[host] = nil }
    }
}
