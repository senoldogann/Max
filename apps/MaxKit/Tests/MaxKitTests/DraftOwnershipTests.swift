import Foundation
import XCTest
@testable import MaxKit

/// Task 720, widened scope: a late answer never erases a newer draft,
/// a picker load never binds to the chat switched to, and a Siri ask
/// never revises an edit or claims ready chips.
@MainActor
final class DraftOwnershipTests: StaleLoadTestCase {

    private let ownerHex = String(repeating: "a", count: 32)
    private let replyHex = String(repeating: "b", count: 32)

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

    /// Finding 3: the edit's success lands after the owner cancelled
    /// and typed a new draft; the new draft survives.
    func testALateEditSuccessKeepsTheNewDraft() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let ownerID = try uuid(fromHex: ownerHex)
        session.beginEditingMessage(ownerID)
        session.setDraft("changed")

        let sending = Task { await session.sendFromComposer(spoken: false, language: "en") }
        let request = try await held("POST /v1/conversations/A/messages/\(ownerHex)/edit")
        // While maxd answers, the owner cancels and writes something else.
        session.cancelEditingMessage()
        session.setDraft("a brand new draft")
        request.answer(#"{"run_id":"run-new","run_state":"running"}"#)
        await sending.value

        XCTAssertEqual(session.draft, "a brand new draft")
        XCTAssertNil(session.editingMessageID)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["changed"])
    }

    /// Finding 4: a pick that started in chat A and finishes in chat B
    /// is dropped; the same pick in the current selection is taken.
    func testAPickFromAnEarlierSelectionNeverBindsToTheNewChat() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineHasAttachments = true
        let pickedInA = session.selectionGeneration

        try await open(session, "B")
        session.engineHasAttachments = true
        let file = PickedAttachment(name: "photo.png", data: Data([0x89, 0x50, 0x4E, 0x47]))
        session.addAttachments([file], selectionGeneration: pickedInA)

        XCTAssertTrue(session.pendingAttachments.isEmpty)
        XCTAssertNil(session.attachmentConversationID)

        session.addAttachments([file], selectionGeneration: session.selectionGeneration)
        XCTAssertEqual(session.pendingAttachments.count, 1)
        XCTAssertEqual(session.attachmentConversationID, "B")
        if let chip = session.pendingAttachments.first {
            session.removePendingAttachment(id: chip.id)
        }
    }

    /// Siri while an edit owns an empty composer: the question waits
    /// in the composer, the edited message is not revised.
    func testSiriWhileEditingDoesNotRevise() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let ownerID = try uuid(fromHex: ownerHex)
        session.beginEditingMessage(ownerID)
        session.setDraft("")

        await session.ask(try XCTUnwrap(MaxQuestion("What is the weather?")))

        XCTAssertEqual(session.editingMessageID, ownerID)
        XCTAssertEqual(session.draft, "What is the weather?")
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertFalse(
            requests.hasArrived("POST /v1/conversations/A/messages/\(ownerHex)/edit")
        )
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "stored reply"])
    }

    /// Siri with a ready chip and an empty draft: the chip is not
    /// claimed; the question waits in the composer.
    func testSiriWithAReadyChipDoesNotClaimIt() async throws {
        let (session, _) = try makeSession()
        try await openExchange(session)
        let chip = PendingAttachment(
            id: UUID(), name: "photo.jpg", kind: .image, byteSize: 10, state: .ready
        )
        session.pendingAttachments = [chip]

        await session.ask(try XCTUnwrap(MaxQuestion("Describe this")))

        XCTAssertEqual(session.pendingAttachments, [chip])
        XCTAssertEqual(session.draft, "Describe this")
        XCTAssertTrue(session.posts.isEmpty)
    }
}
