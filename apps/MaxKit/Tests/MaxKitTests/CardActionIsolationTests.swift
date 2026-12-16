import Foundation
import XCTest
@testable import MaxKit

/// Task 720: a one-shot card action sends its own message and never
/// touches the draft, an edit in progress, a post under review, the
/// reply chip or the attachment chips.
@MainActor
final class CardActionIsolationTests: StaleLoadTestCase {

    private let ownerHex = String(repeating: "a", count: 32)
    private let replyHex = String(repeating: "b", count: 32)

    /// Opens chat A with one finished exchange, revision routes on.
    private func openExchange(_ session: ChatSession) async throws {
        let opening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(
            """
            [{"id":"\(ownerHex)","conversation_id":"A","role":"user",\
            "text":"from A","created_at":"2026-12-11T01:00:00Z","run_id":"run-old","run_state":"done"},\
            {"id":"\(replyHex)","conversation_id":"A","role":"assistant","text":"stored reply",\
            "created_at":"2026-12-11T01:00:05Z","run_id":"run-old"}]
            """
        )
        await opening.value
        session.engineHasMessageEdit = true
    }

    private func readyChip() -> PendingAttachment {
        PendingAttachment(
            id: UUID(), name: "photo.jpg", kind: .image, byteSize: 10, state: .ready
        )
    }

    /// Choosing while editing an earlier message must not revise it:
    /// history, the edit, the draft, the chip and the review stay, and
    /// the choice is its own message replying to the question.
    func testAChoiceWhileEditingLeavesHistoryAndTheEditUntouched() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let ownerID = try uuid(fromHex: ownerHex)
        let questionID = try uuid(fromHex: String(repeating: "c", count: 32))
        var asking = ChatMessage(
            id: questionID, role: .assistant, text: "Which one?", date: Date(), failure: nil
        )
        let question = AskQuestion(
            id: "q1", question: "Which one?",
            options: [
                QuestionOption(id: "1", label: "Yes please", description: ""),
                QuestionOption(id: "2", label: "No thanks", description: ""),
            ],
            fallback: "Which one?"
        )
        asking.questions = [question]
        session.transcript.messages.append(asking)

        session.beginEditingMessage(ownerID)
        XCTAssertEqual(session.editingMessageID, ownerID)
        session.setDraft("changed, not sent")
        let chip = readyChip()
        session.pendingAttachments = [chip]
        let review = PendingChatSend(
            id: UUID(), conversationID: "A", text: "under review", date: Date(),
            spokenLanguage: nil, dictated: false, slash: nil
        )
        session.retryPost = review

        await session.answerQuestion(question, option: question.options[0], in: asking)

        // Nothing the owner was composing moved.
        XCTAssertEqual(session.editingMessageID, ownerID)
        XCTAssertEqual(session.draft, "changed, not sent")
        XCTAssertEqual(session.pendingAttachments, [chip])
        XCTAssertEqual(session.retryPost?.id, review.id)
        XCTAssertFalse(
            requests.hasArrived("POST /v1/conversations/A/messages/\(ownerHex)/edit"),
            "the choice must never take the edit route"
        )
        // History is intact; the choice is appended as its own message.
        XCTAssertEqual(
            session.transcript.messages.map(\.text),
            ["from A", "stored reply", "Which one?", "Yes please"]
        )
        let post = try XCTUnwrap(session.posts.first)
        XCTAssertEqual(session.posts.count, 1)
        XCTAssertEqual(post.text, "Yes please")
        XCTAssertNil(post.attachments)
        XCTAssertEqual(post.replyTarget?.reply.messageID, engineMessageID(questionID))
        XCTAssertNil(post.replyTarget?.reply.itemID)
    }

    /// "Buy with Max" with a typed draft and a ready unrelated chip
    /// sends no attachment and keeps both exactly as they were.
    func testBuyWithMaxKeepsTheDraftAndAReadyChip() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        session.setDraft("a note")
        let chip = readyChip()
        session.pendingAttachments = [chip]
        let card = RichCard(
            id: "call_1:https://shop.example/1", title: "Lamp", subtitle: "Shop",
            price: "€49", url: URL(string: "https://shop.example/1")!, place: 1
        )
        let list = CardList(id: "call_1", fallback: "", cards: [card], messageID: replyHex)

        await session.buyWithMax(card, in: list)

        XCTAssertEqual(session.draft, "a note")
        XCTAssertEqual(session.pendingAttachments, [chip])
        XCTAssertNil(session.replyTarget)
        let post = try XCTUnwrap(session.posts.first)
        XCTAssertEqual(session.posts.count, 1)
        XCTAssertFalse(post.text.isEmpty)
        XCTAssertNotEqual(post.text, "a note")
        XCTAssertNil(post.attachments, "the unrelated chip must not ride along")
        XCTAssertEqual(post.replyTarget?.reply.messageID, replyHex)
        XCTAssertEqual(post.replyTarget?.reply.itemID, "call_1")
        XCTAssertEqual(post.replyTarget?.reply.optionID, "1")
        XCTAssertEqual(session.transcript.messages.last?.text, post.text)
        XCTAssertTrue(session.transcript.messages.last?.attachments.isEmpty ?? false)
    }
}
