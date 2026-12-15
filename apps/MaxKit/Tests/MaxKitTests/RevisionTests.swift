import Foundation
import XCTest
@testable import MaxKit

/// A chat cut back to one message: the transcript that edit and ask-again leave.
///
/// The pure cut is checked on its own here; `RevisionSessionTests` checks the
/// routes the session calls and what it shows once they answer.
@MainActor
final class RevisionTranscriptTests: XCTestCase {

    private let firstID = UUID()
    private let replyID = UUID()
    private let secondID = UUID()
    private let secondReplyID = UUID()

    private func card(id: String, after: UUID) -> ChatApproval {
        ChatApproval(
            id: id, category: .webBrowsing, categories: [.webBrowsing], summary: "Opened a page",
            status: .allowed, afterMessageID: after, isDeciding: false, decisionError: nil
        )
    }

    /// One finished exchange: "first", its reply, "second", its reply.
    private func exchange() -> ChatTranscript {
        var transcript = ChatTranscript.idle(messages: [
            ChatMessage(id: firstID, role: .owner, text: "first", date: Date(), failure: nil),
            ChatMessage(
                id: replyID, role: .assistant, text: "reply to first", date: Date(), failure: nil
            ),
            ChatMessage(id: secondID, role: .owner, text: "second", date: Date(), failure: nil),
            ChatMessage(
                id: secondReplyID, role: .assistant, text: "reply to second", date: Date(),
                failure: nil
            ),
        ])
        transcript.approvals = [card(id: "old", after: firstID)]
        return transcript
    }

    func testEditingAnOlderMessageCutsEverythingAfterIt() {
        let cut = revising(exchange(), id: firstID, text: "first, changed", runID: "run-new")

        XCTAssertEqual(cut.messages.map(\.text), ["first, changed"])
        XCTAssertEqual(cut.messages.first?.runID, "run-new")
        XCTAssertEqual(cut.messages.first?.runState, .running)
        XCTAssertTrue(cut.isRunning)
        XCTAssertEqual(cut.runOwnerMessageID, firstID)
    }

    func testAskingAgainOnAReplyKeepsItsOwnerMessage() {
        let cut = revising(exchange(), id: replyID, text: nil, runID: "run-new")

        XCTAssertEqual(cut.messages.map(\.text), ["first"])
        XCTAssertEqual(cut.messages.first?.id, firstID)
        XCTAssertEqual(cut.messages.first?.runID, "run-new")
        XCTAssertTrue(cut.isRunning)
    }

    func testACutTurnLosesItsFailureCaption() throws {
        var transcript = exchange()
        transcript.messages[2].failure = "Max could not finish that reply."

        let cut = revising(transcript, id: secondID, text: "second", runID: "run-new")

        XCTAssertEqual(cut.messages.map(\.text), ["first", "reply to first", "second"])
        XCTAssertNil(try XCTUnwrap(cut.messages.last).failure)
        XCTAssertNil(cut.failure)
    }

    func testACardAnchoredAboveTheCutStaysAndOneBelowItGoes() {
        var transcript = exchange()
        transcript.approvals.append(card(id: "new", after: secondReplyID))

        let cut = revising(transcript, id: secondID, text: nil, runID: "run-new")

        XCTAssertEqual(cut.approvals.map(\.id), ["old"])
    }

    func testAnUnknownMessageLeavesTheTranscriptAlone() {
        let transcript = exchange()

        XCTAssertEqual(revising(transcript, id: UUID(), text: "x", runID: "run-new"), transcript)
    }
}

/// The session's side of a revision: which route it calls with which message,
/// and what the chat shows once maxd has cut the turn.
@MainActor
final class RevisionSessionTests: StaleLoadTestCase {

    private let ownerHex = String(repeating: "a", count: 32)
    private let replyHex = String(repeating: "b", count: 32)

    private func exchangeJSON(_ id: String) -> String {
        """
        [{"id":"\(ownerHex)","conversation_id":"\(id)","role":"user",\
        "text":"from \(id)","created_at":"2026-12-11T01:00:00Z","run_id":"run-old","run_state":"done"},\
        {"id":"\(replyHex)","conversation_id":"\(id)","role":"assistant","text":"stored reply",\
        "created_at":"2026-12-11T01:00:05Z","run_id":"run-old"}]
        """
    }

    /// Opens chat A with one finished exchange, as an engine that has the
    /// revision routes answers.
    private func openExchange(_ session: ChatSession) async throws {
        let opening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(exchangeJSON("A"))
        await opening.value
        session.engineHasMessageEdit = true
    }

    func testAskingAgainPostsTheRegenerateRouteAndFollowsTheNewRun() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let replyID = try uuid(fromHex: replyHex)

        let asking = Task { await session.askAgain(messageID: replyID) }
        let request = try await held("POST /v1/conversations/A/messages/\(replyHex)/regenerate")
        XCTAssertEqual(request.bodyText, "")
        request.answer(#"{"run_id":"run-new","run_state":"running"}"#)
        await asking.value

        // The cut shows at once: the reply is gone, and the owner turn waits
        // on the new run the chat follows.
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A"])
        XCTAssertEqual(session.transcript.messages.first?.runID, "run-new")
        XCTAssertTrue(session.transcript.isRunning)

        let events = try await held("GET /v1/runs/run-new/events")
        events.openStream()
        events.send(
            HeldEngine.eventFrame(id: 1, json: #"{"type":"text_delta","text":"another reply"}"#)
        )
        events.send(HeldEngine.eventFrame(id: 2, json: #"{"type":"done"}"#))
        await until("the new reply shows") {
            session.transcript.messages.last?.text == "another reply"
        }
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "another reply"])
        // The end of the run refetches the chat; answer it so nothing waits.
        try await held("GET /v1/conversations/A/messages").answer(exchangeJSON("A"))
    }

    func testEditingFromTheComposerPostsTheEditRouteWithTheNewText() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let ownerID = try uuid(fromHex: ownerHex)

        session.beginEditingMessage(ownerID)
        XCTAssertEqual(session.editingMessageID, ownerID)
        XCTAssertEqual(session.draft, "from A")

        session.setDraft("changed")
        let sending = Task { await session.sendFromComposer(spoken: false, language: "en") }
        let request = try await held("POST /v1/conversations/A/messages/\(ownerHex)/edit")
        XCTAssertEqual(request.bodyText, #"{"text":"changed"}"#)
        request.answer(#"{"run_id":"run-new","run_state":"running"}"#)
        await sending.value

        XCTAssertNil(session.editingMessageID)
        XCTAssertEqual(session.draft, "")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["changed"])
    }

    func testAnEditWithALeadingSlashKeepsItsDraftWithoutInvokingOrSending() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        session.engineHasSkills = true
        let ownerID = try uuid(fromHex: ownerHex)
        session.beginEditingMessage(ownerID)
        session.setDraft("/notes as literal prose")

        XCTAssertFalse(session.canUseSkillComposer)
        await session.sendFromComposer(spoken: false, language: "en")
        await session.sendSlashAsText(language: "en")

        XCTAssertEqual(session.editingMessageID, ownerID)
        XCTAssertEqual(session.draft, "/notes as literal prose")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "stored reply"])
        XCTAssertNotNil(session.transcript.failure)
    }

    func testCancelEditingGivesTheComposerBackWithoutChangingTheMessage() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)

        session.beginEditingMessage(try uuid(fromHex: ownerHex))
        session.setDraft("half typed")

        session.cancelEditingMessage()

        XCTAssertNil(session.editingMessageID)
        XCTAssertEqual(session.draft, "")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "stored reply"])
    }

    func testEditWaitsForAnEmptyComposer() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        session.setDraft("half typed")

        session.beginEditingMessage(try uuid(fromHex: ownerHex))

        XCTAssertNil(session.editingMessageID)
        XCTAssertEqual(session.draft, "half typed")
    }

    func testAMessageThatNeverReachedTheEngineOffersNoMenu() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)

        let pending = ChatMessage(
            id: UUID(), role: .owner, text: "not sent", date: Date(), failure: nil
        )
        XCTAssertFalse(session.canRevise(pending))
        XCTAssertTrue(session.canRevise(try XCTUnwrap(session.transcript.messages.last)))
    }

    func testAnOlderEngineOffersNoMenu() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)

        session.engineHasMessageEdit = nil

        XCTAssertFalse(session.canRevise(try XCTUnwrap(session.transcript.messages.last)))
    }

    func testARefusedRevisionKeepsTheTranscriptAndSaysWhy() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)

        let replyID = try uuid(fromHex: replyHex)
        let asking = Task { await session.askAgain(messageID: replyID) }
        let request = try await held("POST /v1/conversations/A/messages/\(replyHex)/regenerate")
        request.answer(
            status: 409, body: #"{"detail":"This chat has a reply in flight. Stop it first."}"#
        )
        await asking.value

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "stored reply"])
        // The engine's own sentence is English; the chat says its own.
        XCTAssertEqual(session.transcript.failure, ownerFacingText(for: .other))
    }
}
