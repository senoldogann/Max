import XCTest

@testable import MaxKit

/// Replying arms the composer's reply row and nothing else (owner,
/// 2026-12-17: the full-screen focus layer of task 926 read badly and
/// showed the reply twice, so the reply lives only in the composer).
@MainActor
final class ReplyArmingTests: DeletedChatTestCase {

    func testReplyArmsTheRowKeepsTheDraftAndFocusesTheComposer() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let original = ChatMessage(id: UUID(), role: .assistant,
                                   text: "The lamp costs €49.", date: .now, failure: nil)
        session.transcript.messages = [original]
        session.setDraft("book that one")
        session.beginReply(to: original)
        XCTAssertNotNil(session.visibleReplyTarget)
        XCTAssertTrue(session.isComposerFocusRequested)
        XCTAssertEqual(session.draft, "book that one", "the draft stays")

        session.clearReplyTarget()
        XCTAssertNil(session.replyTarget)
        XCTAssertEqual(session.draft, "book that one")
    }

    func testASendCarriesTheReplyToAndClearsTheRow() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await session.loadPendingPosts()
        session.engineHasQueue = true
        let original = ChatMessage(id: UUID(), role: .assistant,
                                   text: "The lamp costs €49.", date: .now, failure: nil)
        session.transcript.messages = [original]
        session.beginReply(to: original)
        session.setDraft("book that one")
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)
        XCTAssertEqual(post.replyTarget?.reply,
                       ReplyToIn(messageID: engineMessageID(original.id), itemID: nil))
        XCTAssertNil(session.replyTarget, "the send clears the reply row")
    }
}
