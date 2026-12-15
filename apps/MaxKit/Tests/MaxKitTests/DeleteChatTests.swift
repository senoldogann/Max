import Foundation
import XCTest
@testable import MaxKit

/// Deleting a chat: the list drops the row, a chat still working is
/// refused in words, and deleting the open chat opens the newest
/// remaining one (or a new chat) and drops the deleted chat's cache.
@MainActor
final class DeleteChatTests: XCTestCase {

    func testDeleteDropsTheRow() async {
        DeleteEngine.reset(deleteStatus: 204)
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")
        XCTAssertEqual(list.rows.map(\.id), ["c-newer", "c-old"])

        let deleted = await list.delete(id: "c-old")

        XCTAssertEqual(deleted, .deleted)
        XCTAssertNil(list.failure)
        XCTAssertEqual(list.rows.map(\.id), ["c-newer"])
        XCTAssertTrue(DeleteEngine.requests.contains("DELETE /v1/conversations/c-old"))
    }

    func testDeletingAChatAnotherDeviceAlreadyDeletedCountsAsDeleted() async {
        DeleteEngine.reset(deleteStatus: 404)
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")
        DeleteEngine.chats = ["c-newer"]

        let deleted = await list.delete(id: "c-old")

        XCTAssertEqual(deleted, .deleted)
        XCTAssertNil(list.failure)
        XCTAssertEqual(list.rows.map(\.id), ["c-newer"])
    }

    func testDeleteOfAWorkingChatIsRefusedInWords() async {
        DeleteEngine.reset(deleteStatus: 409)
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")

        let deleted = await list.delete(id: "c-old")

        XCTAssertEqual(deleted, .kept)
        XCTAssertEqual(list.failure, workingChatDeleteRefusal())
        XCTAssertNotEqual(list.failure, #"{"detail":"busy"}"#)
        XCTAssertEqual(list.rows.map(\.id), ["c-newer", "c-old"])
    }

    /// The connection drops while the delete is in flight. The outcome stays
    /// on the list the drawer still reads, so the owner sees why the chat is
    /// still there instead of nothing at all.
    func testADeleteThatLosesTheConnectionKeepsItsReasonOnTheList() async {
        DeleteEngine.reset(deleteStatus: DeleteEngine.noConnection)
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")

        let deleted = await list.delete(id: "c-old")

        // No answer came: maxd may have deleted the chat after all, so the
        // root keeps its own-delete mark (task 379, item 3).
        XCTAssertEqual(deleted, .unknown)
        XCTAssertEqual(list.failure, ownerFacingText(for: .deviceOffline))
        XCTAssertEqual(list.rows.map(\.id), ["c-newer", "c-old"])
    }

    /// A reload fills the list again after a failure, which is what the drawer
    /// does on a reconnect: the list it now holds is no longer empty and keeps
    /// no stale error.
    func testALoadAfterAFailureFillsTheListAgain() async {
        DeleteEngine.reset(deleteStatus: 204)
        DeleteEngine.listFails = true
        let list = SideChatList(client: makeClient())
        await list.load(openConversationID: nil, query: "")
        XCTAssertTrue(list.rows.isEmpty)
        XCTAssertNotNil(list.failure)

        DeleteEngine.listFails = false
        await list.load(openConversationID: nil, query: "")

        XCTAssertEqual(list.rows.map(\.id), ["c-newer", "c-old"])
        XCTAssertNil(list.failure)
    }

    func testDeletingTheOpenChatOpensTheNewestRemainingAndRecaches() async throws {
        DeleteEngine.reset(deleteStatus: 204)
        let client = makeClient()
        let store = try makeCacheStore()
        try store.save(cache(conversationID: "c-old", scope: client.pendingChatScope()))
        let session = ChatSession(
            client: client, speaker: DeleteSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        addTeardownBlock { @MainActor in session.stopWatching() }
        await session.open(conversationID: "c-old")
        XCTAssertEqual(session.openConversationID, "c-old")

        DeleteEngine.chats = ["c-newer"]
        await session.conversationWasDeleted(id: "c-old")

        XCTAssertEqual(session.openConversationID, "c-newer")
        await session.cacheWrite?.value
        XCTAssertEqual(try store.load()?.conversationID, "c-newer")
    }

    func testDeletingTheLastChatOpensANewOneAndDropsTheCache() async throws {
        DeleteEngine.reset(deleteStatus: 204)
        let client = makeClient()
        let store = try makeCacheStore()
        try store.save(cache(conversationID: "c-old", scope: client.pendingChatScope()))
        let session = ChatSession(
            client: client, speaker: DeleteSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        addTeardownBlock { @MainActor in session.stopWatching() }
        await session.open(conversationID: "c-old")

        DeleteEngine.chats = []
        await session.conversationWasDeleted(id: "c-old")

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        await session.cacheWrite?.value
        XCTAssertNil(try store.load())
    }

    func testDeletingAnotherChatDropsOnlyItsCache() async throws {
        DeleteEngine.reset(deleteStatus: 204)
        let store = try makeCacheStore()
        let session = ChatSession(
            client: makeClient(), speaker: DeleteSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        addTeardownBlock { @MainActor in session.stopWatching() }
        await session.open(conversationID: "c-newer")
        await session.cacheWrite?.value
        XCTAssertEqual(try store.load()?.conversationID, "c-newer")

        await session.conversationWasDeleted(id: "c-old")

        XCTAssertEqual(session.openConversationID, "c-newer")
        await session.cacheWrite?.value
        XCTAssertEqual(try store.load()?.conversationID, "c-newer")
    }

    /// Found in recheck-386-r2 (fix 3): after an owner erase the Mac's live
    /// chat still held the erased transcript, and its next cache write put
    /// it back in the cache. An erased session forgets the cache and every
    /// journal, and a later write from it writes nothing.
    func testAnErasedSessionForgetsItsCacheAndWritesNoneAfter() async throws {
        DeleteEngine.reset(deleteStatus: 204)
        let store = try makeCacheStore()
        let session = ChatSession(
            client: makeClient(), speaker: DeleteSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        addTeardownBlock { @MainActor in session.stopWatching() }
        await session.open(conversationID: "c-old")
        await session.cacheWrite?.value
        XCTAssertEqual(try store.load()?.conversationID, "c-old")
        let journal = store.pendingDirectory.appendingPathComponent("pairing", isDirectory: true)
        try FileManager.default.createDirectory(at: journal, withIntermediateDirectories: true)

        await session.forgetAfterOwnerErase()
        session.writeCache()
        await session.cacheWrite?.value
        // A mutation queued now finishes only after every earlier one.
        await store.enqueueMutation {}.value

        XCTAssertTrue(session.isDiscarded)
        XCTAssertNil(try store.load())
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.pendingDirectory.path))
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [DeleteEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    private func makeCacheStore() throws -> ChatCacheStore {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
        return ChatCacheStore(directory: directory)
    }

    /// A cache written by the pairing `scope`, as a start reads it.
    private func cache(conversationID: String, scope: String) -> ChatCache {
        ChatCache(
            version: ChatCache.currentVersion, scope: scope, conversationID: conversationID,
            messages: [], savedAt: Date(timeIntervalSince1970: 0)
        )
    }
}

/// Records sentences nowhere: nothing here is spoken.
@MainActor
private final class DeleteSilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}

/// The smallest maxd that lists two chats, opens them empty, and answers
/// DELETE with the status the test chose; a 204 also drops the chat from
/// the list it serves.
private final class DeleteEngine: URLProtocol {
    /// The delete status that means the request never reached maxd.
    static let noConnection = 0

    nonisolated(unsafe) static var requests: [String] = []
    nonisolated(unsafe) static var chats: [String] = []
    nonisolated(unsafe) static var deleteStatus = 204
    /// When true the list request fails like a dropped connection.
    nonisolated(unsafe) static var listFails = false

    static func reset(deleteStatus: Int) {
        requests = []
        chats = ["c-newer", "c-old"]
        self.deleteStatus = deleteStatus
        listFails = false
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let method = request.httpMethod ?? "GET"
        let path = request.url?.path ?? ""
        Self.requests.append("\(method) \(path)")
        var status = 200
        let body: String
        switch (method, path) {
        case ("GET", "/v1/conversations"):
            if Self.listFails {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            body = "[" + Self.chats.map(Self.conversationJSON).joined(separator: ",") + "]"
        case ("DELETE", let path) where path.hasPrefix("/v1/conversations/"):
            if Self.deleteStatus == Self.noConnection {
                client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet))
                return
            }
            status = Self.deleteStatus
            if status == 204 {
                Self.chats.removeAll { path.hasSuffix("/" + $0) }
            }
            body = status == 204 ? "" : #"{"detail":"busy"}"#
        case ("GET", let path) where path.hasSuffix("/messages"):
            body = "[]"
        case ("GET", let path) where path.hasPrefix("/v1/conversations/"):
            body = Self.conversationJSON(String(path.dropFirst("/v1/conversations/".count)))
        default:
            body = "{}"
        }
        let response = HTTPURLResponse(
            url: request.url!, statusCode: status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func conversationJSON(_ id: String) -> String {
        let created = id == "c-newer" ? "2026-12-11T02:00:00Z" : "2026-12-11T01:00:00Z"
        return """
            {"id":"\(id)","title":"\(id)","created_at":"\(created)",\
            "display_title":"\(id)","last_message_at":"\(created)",\
            "approval_mode":"full_auto","origin":"chat","title_kind":"literal"}
            """
    }
}
