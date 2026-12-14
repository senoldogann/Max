import Foundation
import XCTest
@testable import MaxKit

/// A chat is created on the first send: opening a new chat makes no
/// request, and the first send creates the conversation before sending.
@MainActor
final class CreateOnSendTests: XCTestCase {

    func testStartWithNoChatsOpensAnEmptyChatWithoutCreatingOne() async {
        let session = await makeSession()

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertTrue(session.isConnected)
        XCTAssertFalse(RecordingEngine.posts.contains("/v1/conversations"))
    }

    func testNewChatMakesNoRequest() async {
        let session = await makeSession()

        session.startNewConversation()

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertFalse(RecordingEngine.posts.contains("/v1/conversations"))
    }

    func testAnIdeaFillsTheComposerAndAsksForFocusWithoutSending() async {
        let session = await makeSession()
        session.setDraft("Book a table")

        session.insertIntoComposer("Plan the trip")

        XCTAssertEqual(session.draft, "Book a table\nPlan the trip")
        XCTAssertTrue(session.isComposerFocusRequested)
        XCTAssertFalse(RecordingEngine.posts.contains("/v1/conversations"))
        session.composerFocusHandled()
        XCTAssertFalse(session.isComposerFocusRequested)
    }

    func testFirstSendCreatesTheConversationThenSends() async {
        let session = await makeSession()
        session.setDraft("find a flight")

        await send(session)

        XCTAssertEqual(session.openConversationID, "c-new")
        XCTAssertEqual(
            RecordingEngine.writes,
            ["POST /v1/conversations", "PUT /v1/conversations/c-new/messages"]
        )
        XCTAssertEqual(session.transcript.messages.first?.text, "find a flight")
        XCTAssertFalse(session.transcript.isRunning)
    }

    func testSecondSendReusesTheCreatedConversation() async {
        let session = await makeSession()
        session.setDraft("find a flight")
        await send(session)

        session.setDraft("and a hotel")
        await send(session)

        XCTAssertEqual(session.openConversationID, "c-new")
        XCTAssertEqual(
            RecordingEngine.writes,
            [
                "POST /v1/conversations",
                "PUT /v1/conversations/c-new/messages",
                "PUT /v1/conversations/c-new/messages",
            ]
        )
    }

    func testAskFirstSwitchInANewChatCreatesTheConversationThenSetsTheMode() async {
        let session = await makeSession()
        XCTAssertTrue(session.canSetApprovalMode)

        await session.setApprovalMode(.askRisky)

        XCTAssertEqual(session.openConversationID, "c-new")
        XCTAssertEqual(session.approvalMode, .askRisky)
        XCTAssertNil(session.approvalModeError)
        XCTAssertEqual(
            RecordingEngine.requests.filter { $0.method != "GET" }.map { "\($0.method) \($0.path)" },
            ["POST /v1/conversations", "PATCH /v1/conversations/c-new"]
        )
    }

    func testAQuickAskQuestionIsSentThroughTheChatWhenTheComposerIsEmpty() async {
        let session = await makeSession()

        let delivery = await session.sendQuickAsk("  what is on today?\n", language: "en-US")
        await session.postTask?.value
        await session.replyTask?.value

        XCTAssertEqual(delivery, .sent)
        XCTAssertEqual(session.draft, "")
        XCTAssertEqual(session.transcript.messages.first?.text, "what is on today?")
        XCTAssertEqual(
            RecordingEngine.writes,
            ["POST /v1/conversations", "PUT /v1/conversations/c-new/messages"]
        )
    }

    func testAQuickAskQuestionNeverReplacesOrSendsTheOwnersDraft() async {
        let session = await makeSession()
        session.setDraft("Book a table")

        let delivery = await session.sendQuickAsk("what is on today?", language: "en-US")

        XCTAssertEqual(delivery, .inComposer)
        XCTAssertEqual(session.draft, "Book a table\nwhat is on today?")
        XCTAssertTrue(session.isComposerFocusRequested)
        XCTAssertFalse(RecordingEngine.posts.contains("/v1/conversations"))
        XCTAssertTrue(session.transcript.messages.isEmpty)
    }

    /// Sends the draft and waits for the queued post and its reply.
    private func send(_ session: ChatSession) async {
        await session.send(spoken: false, language: "en-US")
        await session.postTask?.value
        await session.replyTask?.value
    }

    /// A session connected to the recording engine, started with no chats.
    private func makeSession() async -> ChatSession {
        RecordingEngine.requests = []
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [RecordingEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(client: client, speaker: SilentSpeaker(), cacheStore: nil, lastReached: nil)
        await session.start()
        XCTAssertTrue(session.isConnected)
        addTeardownBlock { @MainActor in session.stopWatching() }
        return session
    }
}

/// Records sentences nowhere: a send here is typed, so nothing is spoken.
@MainActor
private final class SilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}

/// The smallest maxd that lets a chat session connect and send: no chats
/// until one is created, and one run that ends at once.
private final class RecordingEngine: URLProtocol {
    nonisolated(unsafe) static var requests: [(method: String, path: String)] = []

    /// The paths the session posted to, in order.
    nonisolated(unsafe) static var posts: [String] {
        requests.filter { $0.method == "POST" }.map(\.path)
    }

    /// Every write as "METHOD path", with a queued message's own id dropped
    /// from its PUT path, in order.
    nonisolated(unsafe) static var writes: [String] {
        requests.filter { $0.method == "POST" || $0.method == "PUT" }.map { request in
            let path = request.method == "PUT"
                ? request.path.split(separator: "/").dropLast().joined(separator: "/") : request.path
            return "\(request.method) \(request.method == "PUT" ? "/" + path : path)"
        }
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
        Self.requests.append((method, path))
        let body: String
        switch (method, path) {
        case ("GET", "/v1/health"):
            body = #"{"status":"ok"}"#
        case ("GET", "/v1/version"):
            body = #"{"api_version":\#(ClientVersion.current.apiVersion),"engine_version":"test","chat_queue":true}"#
        case ("GET", "/v1/conversations"):
            body = "[]"
        case ("GET", "/v1/conversations/c-new/messages"):
            body = "[]"
        case ("POST", "/v1/conversations"):
            body = #"{"id":"c-new","title":null,"created_at":"2026-12-10T04:00:00Z","approval_mode":"full_auto","origin":"chat","title_kind":"literal"}"#
        case ("PATCH", "/v1/conversations/c-new"):
            body = #"{"id":"c-new","title":null,"created_at":"2026-12-10T04:00:00Z","approval_mode":"ask_risky","origin":"chat","title_kind":"literal"}"#
        case ("PUT", let path) where path.hasPrefix("/v1/conversations/c-new/messages/"):
            body = #"{"run_id":"r1","run_state":"running"}"#
        case ("GET", "/v1/runs/r1/events"):
            body = "data: " + #"{"type":"done"}"# + "\n\n"
        default:
            body = "{}"
        }
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: 200,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
