import Foundation
import XCTest
@testable import MaxKit

/// A reply whose run state this build has no name for is followed like a
/// running one (task 529): the owner's message streams its reply instead of
/// waiting for the next chat load.
@MainActor
final class ChatUnknownRunStateTests: StaleLoadTestCase {

    /// A newer engine answers the chat load with a state this build does not
    /// know. The chat still opens the run's stream, so the reply arrives
    /// instead of waiting for the next chat load.
    func testAChatWithAnUnknownRunStateFollowsTheReply() async throws {
        let (session, _) = try makeSession()
        let opening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(
            HeldEngine.stateMessagesJSON(
                conversationID: "A", text: "from A",
                hexID: String(repeating: "a", count: 32), runID: "run-a", runState: "paused"
            )
        )
        await opening.value

        let events = try await held("GET /v1/runs/run-a/events")
        events.openStream()
        events.send(
            HeldEngine.eventFrame(id: 1, json: #"{"type":"text_delta","text":"streaming"}"#)
        )
        await until("the reply streams into the chat") {
            session.transcript.messages.map(\.text) == ["from A", "streaming"]
        }
        XCTAssertTrue(session.transcript.isRunning)
    }

    /// The states a chat follows, and the ones it leaves alone: a state this
    /// build does not know counts as unfinished, so its run is followed.
    func testOnlyFinishedRunStatesAreNotFollowed() {
        XCTAssertTrue(ChatRunState.queued.isUnfinished)
        XCTAssertTrue(ChatRunState.running.isUnfinished)
        XCTAssertTrue(ChatRunState.unknown("paused").isUnfinished)
        XCTAssertFalse(ChatRunState.done.isUnfinished)
        XCTAssertFalse(ChatRunState.error.isUnfinished)
    }
}
