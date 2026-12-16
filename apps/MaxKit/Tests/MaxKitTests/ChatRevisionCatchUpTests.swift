import Foundation
import XCTest
@testable import MaxKit

/// Task 750, review of d7a237a5: the last stream remembered the other
/// device's change token but missed revisions that added no message id.
final class ChatRevisionCatchUpTests: XCTestCase {
    private func owner(id: UUID, text: String, run: String) -> ChatMessage {
        var message = ChatMessage(id: id, role: .owner, text: text, date: .now, failure: nil)
        message.runID = run
        return message
    }

    func testAskingAgainCanChangeOnlyTheRun() {
        let first = owner(id: UUID(), text: "same", run: "old")
        let retry = owner(id: first.id, text: first.text, run: "new")
        XCTAssertTrue(storedChatAddsToScreen(stored: [retry], shown: [first]))
    }

    func testAnEditCanKeepTheOwnerID() {
        let first = owner(id: UUID(), text: "old", run: "r1")
        let edited = owner(id: first.id, text: "edited", run: "r1")
        XCTAssertTrue(storedChatAddsToScreen(stored: [edited], shown: [first]))
    }

    func testAStoredTailCanDisappearWithoutAnyNewID() {
        let first = owner(id: UUID(), text: "keep", run: "r1")
        let cut = owner(id: UUID(), text: "later", run: "r2")
        var reply = ChatMessage(id: UUID(), role: .assistant, text: "old", date: .now, failure: nil)
        reply.runID = "r1"
        XCTAssertTrue(storedChatAddsToScreen(stored: [first], shown: [first, cut]))
        XCTAssertTrue(storedChatAddsToScreen(stored: [first], shown: [first, reply]))
    }

    func testOnlyTheSameRunsStreamedReplyCanStandForAStoredReply() {
        let first = owner(id: UUID(), text: "hello", run: "r1")
        var saved = ChatMessage(id: UUID(), role: .assistant, text: "hi", date: .now, failure: nil)
        saved.runID = "r1"
        var shown = ChatMessage(id: UUID(), role: .assistant, text: "hi", date: .now, failure: nil)
        XCTAssertFalse(storedChatAddsToScreen(stored: [first, saved], shown: [first, shown]))
        shown.runID = "other"
        XCTAssertTrue(storedChatAddsToScreen(stored: [first, saved], shown: [first, shown]))
    }
}

@MainActor
final class ChatRevisionCatchUpSessionTests: DeletedChatTestCase {
    /// A remote edit lands between Done's card refetch and the final catch-up.
    /// No foreground tick or new send should be needed to follow that edit.
    func testLastStreamFollowsRemoteEditAndKeepsLocalReview() async throws {
        let (session, store) = try makeSession()
        let events = try await openRunning(session, "A", runID: "old")
        let stream = try XCTUnwrap(session.replyTask)
        let owner = try XCTUnwrap(session.transcript.messages.first?.id)
        _ = try await addUnsentMessages(["pending"], to: session, in: "A")
        session.engineServesChangeToken = true

        events.send(HeldEngine.eventFrame(id: 1, json: #"{"type":"done"}"#))
        events.finish()
        try await held("GET /v1/conversations/A/messages").answer(
            """
            [{"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"A","role":"user",\
            "text":"from A","created_at":"2026-12-11T01:00:00Z","run_id":"old","run_state":"done"},\
            {"id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","conversation_id":"A","role":"assistant",\
            "text":"old reply","created_at":"2026-12-11T01:00:05Z","run_id":"old"}]
            """
        )
        try await held("GET /v1/conversations/A/change").answer(#"{"change_token":"edited"}"#)
        try await held("GET /v1/conversations/A/messages").answer(
            HeldEngine.runningMessagesJSON(
                conversationID: "A", text: "edited", hexID: String(repeating: "a", count: 32),
                runID: "fresh"
            )
        )
        await settle(stream, "the old stream caught up")

        XCTAssertEqual(session.transcript.messages.map(\.text), ["edited", "pending"])
        XCTAssertEqual(session.transcript.messages.first?.id, owner)
        XCTAssertEqual(session.transcript.messages.first?.runID, "fresh")
        XCTAssertEqual(session.transcript.messages.last?.needsSendReview, true)
        XCTAssertEqual(session.changeBaseline?.token, "edited")
        XCTAssertTrue(session.transcript.isRunning)
        try await assertCache(store, holds: "A", texts: ["edited"], after: session)
        _ = try XCTUnwrap(session.replyTask)
        try await held("GET /v1/runs/fresh/events").openStream()
    }

    func testCatchUpCannotCutOffAMessageAcceptedDuringTheRead() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineServesChangeToken = true
        let catchUp = Task { await session.catchUpAfterStream(id: "A") }
        try await held("GET /v1/conversations/A/change").answer(#"{"change_token":"before"}"#)
        let history = try await held("GET /v1/conversations/A/messages")
        var fresh = ChatMessage(id: UUID(), role: .owner, text: "new", date: .now, failure: nil)
        fresh.runID = "accepted"
        session.transcript.messages.append(fresh)
        history.answer(messagesJSON("A", text: "from A"))
        await settle(catchUp, "the late history was discarded")

        XCTAssertEqual(session.transcript.messages.last, fresh)
        XCTAssertNil(session.changeBaseline)
    }

    func testCatchUpKeepsAPartialAnswerAndUnsentBubbleWhenTheStoredTurnMatches() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineServesChangeToken = true
        let partial = ChatMessage(id: UUID(), role: .assistant, text: "partial", date: .now, failure: nil)
        session.transcript.messages.append(partial)
        session.transcript.completedReplyID = partial.id
        session.transcript.failure = "stream ended"
        _ = try await addUnsentMessages(["pending"], to: session, in: "A")
        let shown = session.transcript

        let catchUp = Task { await session.catchUpAfterStream(id: "A") }
        try await held("GET /v1/conversations/A/change").answer(#"{"change_token":"same"}"#)
        try await answerMessages("A")
        await settle(catchUp, "the stored owner still matched")

        XCTAssertEqual(session.transcript, shown)
        XCTAssertEqual(session.changeBaseline?.token, "same")
    }

    func testReopeningTheSameChatDropsAnEarlierToken() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineServesChangeToken = true
        let catchUp = Task { await session.catchUpAfterStream(id: "A") }
        let change = try await held("GET /v1/conversations/A/change")
        try await open(session, "B")
        try await open(session, "A")
        change.answer(#"{"change_token":"stale"}"#)
        await settle(catchUp, "the previous selection dropped its token")

        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"))
        XCTAssertNil(session.changeBaseline)
    }
}
