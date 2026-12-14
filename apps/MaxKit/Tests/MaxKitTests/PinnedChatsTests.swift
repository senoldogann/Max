import Foundation
import XCTest
@testable import MaxKit

/// Pinning a chat (task 462): the wire field, the toggle request, the
/// row model pinned-first order, and the localized toggle words. The stub
/// engine records the request and answers the conversation routes.
@MainActor
final class PinnedChatsTests: XCTestCase {

    func testPinnedChatsComeFirstNewestFirstAmongPinned() {
        let locale = Locale(identifier: "en_US")
        let rows = sideChatRows(
            from: [
                conversation("new", createdAt: "2026-12-10T09:00:00Z"),
                conversation("pinned-old", createdAt: "2026-12-01T09:00:00Z", pinned: true),
                conversation("pinned-new", createdAt: "2026-12-05T09:00:00Z", pinned: true),
            ],
            excluding: nil, locale: locale
        )
        XCTAssertEqual(rows.map(\.id), ["pinned-new", "pinned-old", "new"])
        XCTAssertEqual(rows.map(\.pinned), [true, true, false])
    }

    func testADecodedConversationCarriesItsPinAndAMissingOneReadsUnpinned() throws {
        let pinnedJSON = #"{"id":"c1","title":null,"created_at":"2026-12-10T09:00:00Z","pinned":true,"origin":"chat","title_kind":"literal"}"#
        let pinned = try JSONDecoder().decode(ConversationOut.self, from: Data(pinnedJSON.utf8))
        XCTAssertTrue(pinned.pinned)

        let plainJSON = #"{"id":"c1","title":null,"created_at":"2026-12-10T09:00:00Z","origin":"chat","title_kind":"literal"}"#
        let plain = try JSONDecoder().decode(ConversationOut.self, from: Data(plainJSON.utf8))
        XCTAssertFalse(plain.pinned)
    }

    func testSetPinnedSendsOnlyThePinInAPatch() async throws {
        PinEngine.reset()
        let client = makeClient()
        let updated = try await client.setPinned(conversationID: "42", pinned: true)
        XCTAssertTrue(updated.pinned)
        XCTAssertEqual(PinEngine.lastMethod, "PATCH")
        XCTAssertEqual(PinEngine.lastPath, "/v1/conversations/42")
        let body = try XCTUnwrap(PinEngine.lastBodyJSON)
        XCTAssertEqual(Set(body.keys), ["pinned"])
        XCTAssertEqual(body["pinned"] as? Bool, true)
    }

    func testSetPinnedOnTheListReloadsWithThePinFirst() async {
        PinEngine.reset()
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")
        XCTAssertEqual(list.rows.map(\.id), ["newer", "older"])
        await list.setPinned(id: "older", pinned: true)
        XCTAssertEqual(list.rows.map(\.id), ["older", "newer"])
        XCTAssertEqual(list.rows.first?.pinned, true)
        XCTAssertNil(list.failure)
    }

    func testPinToggleWordsInEnglishAndTurkish() {
        XCTAssertEqual(pinToggleTitle(pinned: false, locale: Locale(identifier: "en_US")), "Pin chat")
        XCTAssertEqual(pinToggleTitle(pinned: true, locale: Locale(identifier: "en_US")), "Unpin chat")
        XCTAssertEqual(pinToggleTitle(pinned: false, locale: Locale(identifier: "tr")), "Sohbeti sabitle")
        XCTAssertEqual(pinToggleTitle(pinned: true, locale: Locale(identifier: "tr")), "Sabitlemeyi kaldır")
    }

    private func conversation(
        _ id: String, createdAt: String = "2026-12-10T09:00:00Z", pinned: Bool = false
    ) -> ConversationOut {
        ConversationOut(
            id: id,
            title: nil,
            createdAt: createdAt,
            displayTitle: nil,
            lastMessageAt: createdAt,
            preview: nil,
            pinned: pinned,
            approvalMode: "full_auto",
            origin: .chat,
            titleKind: .literal
        )
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PinEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }
}

/// Records the pin requests and answers the conversation routes: a PATCH
/// echoes the pin it was sent, the list serves the older chat pinned when
/// `listPinned` is set, newest first otherwise.
private final class PinEngine: URLProtocol {
    nonisolated(unsafe) private(set) static var lastMethod: String?
    nonisolated(unsafe) private(set) static var lastPath: String?
    nonisolated(unsafe) private(set) static var lastBody: Data?
    nonisolated(unsafe) static var listPinned = false

    static var lastBodyJSON: [String: Any]? {
        guard let lastBody,
            let parsed = try? JSONSerialization.jsonObject(with: lastBody)
        else { return nil }
        return parsed as? [String: Any]
    }

    static func reset() {
        lastMethod = nil
        lastPath = nil
        lastBody = nil
        listPinned = false
    }

    override static func canInit(with request: URLRequest) -> Bool { true }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        Self.lastMethod = request.httpMethod
        Self.lastPath = request.url?.path
        Self.lastBody = request.httpBody ?? Self.read(request.httpBodyStream)
        let (status, body) = Self.answer(path: Self.lastPath ?? "")
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func answer(path: String) -> (Int, String) {
        if path == "/v1/conversations", lastMethod == "GET" {
            let older = conversationJSON(id: "older", pinned: listPinned, at: "2026-12-09T09:00:00Z")
            let newer = conversationJSON(id: "newer", pinned: false, at: "2026-12-10T09:00:00Z")
            return (200, "[\(newer),\(older)]")
        }
        if path.hasPrefix("/v1/conversations/") {
            let id = String(path.dropFirst("/v1/conversations/".count))
            let pinned = (lastBodyJSON?["pinned"] as? Bool) ?? false
            if id == "older" { listPinned = pinned }
            return (200, conversationJSON(id: id, pinned: pinned, at: "2026-12-10T09:00:00Z"))
        }
        return (204, "")
    }

    private static func conversationJSON(id: String, pinned: Bool, at: String) -> String {
        #"{"id":""# + id + #"","title":null,"created_at":""# + at
            + #"","pinned":"# + (pinned ? "true" : "false")
            + #","approval_mode":"full_auto","origin":"chat","title_kind":"literal"}"#
    }

    private static func read(_ stream: InputStream?) -> Data? {
        guard let stream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(buffer, count: count)
        }
        return data
    }
}
