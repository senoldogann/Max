import Foundation
import XCTest
@testable import MaxKit

/// Replies, stops and approval switches that end after another chat was
/// opened never touch the chat open now (task 348, findings 2 and 7).
@MainActor
final class ChatStaleRunTests: StaleLoadTestCase {

    private func frame(_ id: Int, _ json: String) -> String {
        HeldEngine.eventFrame(id: id, json: json)
    }

    /// A reply streams into A through the followed run, the owner opens B,
    /// and more events for A arrive: B's screen and cache stay as B opened
    /// them, and A, opened again, shows the reply the engine stored.
    func testAFollowedReplyOfTheOldChatNeverReachesTheNewChat() async throws {
        let (session, store) = try makeSession()
        let events = try await openRunning(session, "A", runID: "run-a")
        events.send(frame(1, #"{"type":"text_delta","text":"partial reply"}"#))
        await until("the streamed reply shows in A") {
            session.transcript.messages.last?.text == "partial reply"
        }
        XCTAssertTrue(session.transcript.isRunning)

        try await open(session, "B")
        await until("the stream of A is cancelled") { self.requests.isStopped(events) }
        events.send(frame(2, #"{"type":"text_delta","text":"late text for A"}"#))
        events.send(frame(3, #"{"type":"tool_call","id":"t1","name":"web_search"}"#))
        events.send(frame(4, #"{"type":"done"}"#))

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertFalse(session.transcript.isRunning)
        XCTAssertNil(session.transcript.activeToolName)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)

        let reopening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(
            #"""
            [{"id":"\#(String(repeating: "a", count: 32))","conversation_id":"A","role":"user",\#
            "text":"from A","created_at":"2026-12-11T01:00:00Z","run_id":"run-a","run_state":"done"},\#
            {"id":"\#(String(repeating: "b", count: 32))","conversation_id":"A","role":"assistant",\#
            "text":"stored reply","created_at":"2026-12-11T01:00:05Z"}]
            """#
        )
        await reopening.value
        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "stored reply"])
        XCTAssertFalse(session.transcript.isRunning)
    }

    /// maxd comes back while A's reply streams through the followed run: the
    /// stream is left alone and the stored messages do not replace the
    /// transcript under it. No reload is even asked for.
    func testAReconnectLeavesAReplyThatIsStreamingAlone() async throws {
        let (session, _) = try makeSession()
        let events = try await openRunning(session, "A", runID: "run-a")
        events.send(frame(1, #"{"type":"text_delta","text":"partial reply"}"#))
        await until("the streamed reply shows in A") {
            session.transcript.messages.last?.text == "partial reply"
        }
        await loseConnection(session)

        let reconnect = Task {
            await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        }
        await until("the chat is live again") { session.connectionState == .live }
        await reconnect.value

        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"))
        XCTAssertTrue(session.transcript.isRunning)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "partial reply"])

        events.send(frame(2, #"{"type":"text_delta","text":" and more"}"#))
        events.send(frame(3, #"{"type":"tool_call","id":"t1","name":"web_search"}"#))
        await until("the stream goes on after the reconnect") {
            session.transcript.activeToolName == "web_search"
        }
        XCTAssertEqual(
            session.transcript.messages.map(\.text), ["from A", "partial reply and more"]
        )
    }

    /// A's stop is still being sent when the owner opens B, and the engine
    /// then answers 500: B shows no failure. The failure is for A.
    func testAFailedStopOfTheOldChatDoesNotShowOnTheNewChat() async throws {
        let (session, _) = try makeSession()
        _ = try await openRunning(session, "A", runID: "run-a")
        XCTAssertNotNil(session.runningRunID)
        let stopping = Task { await session.stopCurrentRun() }
        let stop = try await held("POST /v1/runs/run-a/stop")

        try await open(session, "B")
        stop.answer(status: 500, body: #"{"detail":"boom"}"#)
        await stopping.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertFalse(session.isStoppingRun)
    }

    /// The same failure with no other chat opened still shows under the
    /// chat that was stopped.
    func testAFailedStopShowsOnTheChatThatWasStopped() async throws {
        let (session, _) = try makeSession()
        _ = try await openRunning(session, "A", runID: "run-a")
        let stopping = Task { await session.stopCurrentRun() }
        let stop = try await held("POST /v1/runs/run-a/stop")

        stop.answer(status: 500, body: #"{"detail":"boom"}"#)
        await stopping.value

        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertNotNil(session.transcript.failure)
    }

    /// A's stop is still being sent when the owner opens B and then A again,
    /// and the engine answers 500: the failure shows on A, the chat it was
    /// for, open again by then (re-check 2, finding 2).
    func testAFailedStopShowsOnTheStoppedChatOpenedAgain() async throws {
        let (session, _) = try makeSession()
        _ = try await openRunning(session, "A", runID: "run-a")
        let stopping = Task { await session.stopCurrentRun() }
        let stop = try await held("POST /v1/runs/run-a/stop")

        try await open(session, "B")
        _ = try await openRunning(session, "A", runID: "run-a")
        stop.answer(status: 500, body: #"{"detail":"boom"}"#)
        await stopping.value

        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertNotNil(session.transcript.failure, "the stop failure was dropped while A was open")
        XCTAssertFalse(session.isStoppingRun)
    }

    /// A's approval switch fails after the owner opened B: B keeps its own
    /// mode and shows no switch error.
    func testAFailedApprovalSwitchOfTheOldChatDoesNotShowOnTheNewChat() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let switching = Task { await session.setApprovalMode(.askRisky) }
        let patch = try await held("PATCH /v1/conversations/A")

        try await open(session, "B")
        patch.answer(status: 500, body: #"{"detail":"boom"}"#)
        await switching.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.approvalMode, .fullAuto)
        XCTAssertNil(session.approvalModeError)
    }

    /// A's approval switch succeeds after the owner opened B: B keeps its
    /// own mode.
    func testASuccessfulApprovalSwitchOfTheOldChatDoesNotChangeTheNewChat() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let switching = Task { await session.setApprovalMode(.askRisky) }
        let patch = try await held("PATCH /v1/conversations/A")

        try await open(session, "B")
        patch.answer(
            HeldEngine.conversationJSON("A").replacingOccurrences(
                of: "full_auto", with: "ask_risky"
            )
        )
        await switching.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.approvalMode, .fullAuto)
        XCTAssertNil(session.approvalModeError)
    }
}
