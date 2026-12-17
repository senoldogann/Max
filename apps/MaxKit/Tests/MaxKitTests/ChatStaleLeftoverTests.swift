import Foundation
import XCTest
@testable import MaxKit

/// Leftovers from the independent review of the stale-load fix (task 356):
/// a conversation created for a chat the owner already left, the connected
/// flag after a dropped start, and a half-streamed reply in the cache.
/// Each test drives a held engine, so the order of answers is the test's.
@MainActor
final class ChatStaleLeftoverTests: StaleLoadTestCase {

    private let versionJSON = #"{"api_version":3,"engine_version":"1.0","chat_queue":true}"#

    /// The first send of a new chat creates its conversation and the owner
    /// opens B meanwhile: the created chat belongs to nobody, so it is
    /// deleted on maxd instead of staying as an empty row in the drawer.
    /// Before the fix nothing deleted it.
    func testAConversationCreatedAfterASwitchIsDeleted() async throws {
        let (session, _) = try makeSession()
        session.setDraft("hi")
        let sending = Task { await session.send(spoken: false, language: "en") }
        let create = try await held("POST /v1/conversations")
        try await open(session, "B")

        create.answer(HeldEngine.conversationJSON("N"))
        let deletion = try await held("DELETE /v1/conversations/N")
        deletion.answer(status: 204, body: "")
        await sending.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertEqual(session.draft, "hi")
        XCTAssertTrue(session.posts.isEmpty)
    }

    /// The first send of a new chat is creating its conversation when the
    /// owner starts another new chat and sends there: the second send
    /// creates its own conversation. Found merging main into the stale-load
    /// fix (task 434): the second send joined the first creation (task 429
    /// shares one creation), which the first caller then deleted as an
    /// orphan, so the newer chat adopted a deleted conversation.
    func testASendInANewerNewChatDoesNotJoinTheLeftChatsCreation() async throws {
        let (session, _) = try makeSession()
        session.setDraft("one")
        let first = Task { await session.send(spoken: false, language: "en") }
        let create = try await held("POST /v1/conversations")
        session.startNewConversation()
        session.setDraft("two")
        let second = Task { await session.send(spoken: false, language: "en") }
        let secondCreate = try await held("POST /v1/conversations")

        create.answer(HeldEngine.conversationJSON("N"))
        try await held("DELETE /v1/conversations/N").answer(status: 204, body: "")
        await first.value
        secondCreate.answer(HeldEngine.conversationJSON("M"))
        await second.value

        XCTAssertEqual(session.openConversationID, "M")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["two"])
    }

    /// A cold start is in flight and opening B fails with an answer from
    /// maxd (500), then the start's result is dropped as stale. maxd
    /// answered, so the chat is connected; before the fix nothing set the
    /// flag and the avatar showed disconnected until something else moved
    /// the state. The start also reports itself superseded, so a root does
    /// not route on its version check.
    func testAFailedOpenDuringAStartLeavesTheChatConnected() async throws {
        let (session, _) = try makeSession()
        let starting = Task { await session.start() }
        let version = try await held("GET /v1/version")
        let list = try await held("GET /v1/conversations")

        let opening = Task { await session.open(conversationID: "B") }
        try await answerMode("B")
        try await held("GET /v1/conversations/B/messages")
            .answer(status: 500, body: #"{"detail":"boom"}"#)
        await opening.value

        XCTAssertTrue(session.isConnected, "maxd answered the open, so the chat is connected")
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertFalse(session.isReadOnly)
        XCTAssertNotNil(session.transcript.failure)

        version.answer(
            String(versionJSON.dropLast()) + #","push_notifier_running":false}"#
        )
        list.answer("[]")
        let outcome = await starting.value
        guard case .superseded(.success(_)) = outcome else {
            XCTFail("the dropped start did not report itself superseded: \(outcome)")
            return
        }
        XCTAssertTrue(session.isConnected)
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.pushAvailability, .unverified)
        XCTAssertFalse(session.pushAvailability.permitsPrompt)
    }

    /// The version check of a start the owner already moved past fails
    /// while B is open: B stays open and connected, and the outcome says
    /// superseded, so a root leaves B alone instead of routing the failed
    /// check to its unavailable or offline state.
    func testAStaleStartFailureReportsItselfSuperseded() async throws {
        let (session, _) = try makeSession()
        let starting = Task { await session.start() }
        let version = try await held("GET /v1/version")
        let list = try await held("GET /v1/conversations")
        try await open(session, "B")

        version.fail(.notConnectedToInternet)
        list.fail(.notConnectedToInternet)
        let outcome = await starting.value

        guard case .superseded(.failure(_)) = outcome else {
            XCTFail("the dropped start did not report itself superseded: \(outcome)")
            return
        }
        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertTrue(session.isConnected)
        XCTAssertEqual(session.connectionState, .live)
    }

    /// A reachable poll while the state is already live still repairs the
    /// flags a dropped start left behind. Before the fix the live-to-live
    /// transition returned at once and the chat stayed disconnected.
    func testAReachablePollRepairsALiveButDisconnectedChat() async throws {
        let (session, _) = try makeSession()
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertFalse(session.isConnected)

        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)

        XCTAssertTrue(session.isConnected)
        XCTAssertFalse(session.isReadOnly)
        XCTAssertEqual(session.connectionState, .live)
    }

    /// maxd is lost while a reply streams: the cache keeps the history up
    /// to the owner's message, never the half reply, which a cold start
    /// offline would paint as a finished one. Before the fix the half
    /// reply was cached.
    func testALostEngineDoesNotCacheTheHalfReply() async throws {
        let (session, store) = try makeSession()
        let events = try await openRunning(session, "A", runID: "run-a")
        await streamPartialAnswer(events, into: session)

        await session.applyConnectionSignal(
            .unreachable, error: URLError(.notConnectedToInternet), saveCache: true
        )

        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertEqual(visibleTexts(session), ["from A", "half reply"])
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    /// The reply stream itself drops with the engine and every reconnect
    /// drops too, until the client gives up: the half reply stays on
    /// screen, and the cache the drop writes still holds no half reply.
    func testADroppedStreamDoesNotCacheTheHalfReply() async throws {
        let (session, store) = try makeSession()
        let events = try await openRunning(session, "A", runID: "run-a")
        await streamPartialAnswer(events, into: session)

        events.fail(.notConnectedToInternet)
        // One drop is not the end: the client reconnects and resumes from
        // the last event. The dropped connection delivered events, so it
        // counts as the first failure in a row; fail every reconnect as
        // well, and the client gives up after maxEventAttempts in a row
        // and the reply stream throws the connection error.
        for _ in 1..<MaxClient.maxEventAttempts {
            try await held("GET /v1/runs/run-a/events").fail(.notConnectedToInternet)
        }
        await until("the chat went lost") { session.connectionState == .lost }
        // The stream's own cache write follows the lost transition's.
        await until("the half reply is still on screen") {
            visibleTexts(session) == ["from A", "half reply"]
        }

        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    /// Task 681: a pre-tool sentence is narration; the following candidate
    /// answer must still survive a lost connection, including buffered text.
    private func streamPartialAnswer(_ events: HeldRequest, into session: ChatSession) async {
        for (index, json) in [
            #"{"type":"text_delta","text":"I will search."}"#,
            #"{"type":"tool_call","id":"t1","name":"web_search"}"#,
            #"{"type":"text_delta","text":"half"}"#,
            #"{"type":"text_delta","text":" reply"}"#,
        ].enumerated() {
            events.send(HeldEngine.eventFrame(id: index + 1, json: json))
        }
        await until("the actual reply has a buffered second delta") {
            session.transcript.messages.map(\.text) == ["from A", "half"]
                && session.pendingReply.text == " reply"
        }
        XCTAssertEqual(visibleTexts(session), ["from A"])
    }

    private func visibleTexts(_ session: ChatSession) -> [String] {
        chatTimelineRows(session.transcript).compactMap {
            if case .message(let message) = $0 { return message.text }
            return nil
        }
    }
}
