import Foundation
import XCTest

@testable import MaxKit

/// The reply focus layer (task 926): cap, closing drag, and the
/// chip-shared state — close keeps draft and target, send keeps `reply_to`.
@MainActor
final class ReplyFocusTests: DeletedChatTestCase {

    func testTheQuoteCapsAt216Or40PercentOfTheVisibleHeight() {
        XCTAssertEqual(replyFocusQuoteCap(visibleHeight: 800), 216)
        XCTAssertEqual(replyFocusQuoteCap(visibleHeight: 540), 216)
        XCTAssertEqual(replyFocusQuoteCap(visibleHeight: 400), 160)
        XCTAssertEqual(replyFocusQuoteCap(visibleHeight: 0), 0)
        XCTAssertEqual(replyFocusQuoteCap(visibleHeight: -100), 0)
    }

    func testOnlyADragDownPast90PointsClosesTheLayer() {
        XCTAssertFalse(replyFocusDragCloses(translationHeight: 90))
        XCTAssertTrue(replyFocusDragCloses(translationHeight: 91))
        XCTAssertFalse(replyFocusDragCloses(translationHeight: -120))
    }

    func testClosingKeepsDraftAndTargetAndReopeningRestoresThem() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let original = ChatMessage(id: UUID(), role: .assistant,
                                   text: "The lamp costs €49.", date: .now, failure: nil)
        session.transcript.messages = [original]
        session.beginReply(to: original)
        let target = try XCTUnwrap(session.replyTarget)
        XCTAssertTrue(session.isReplyFocusPresented, "replying opens the layer")
        session.setDraft("book that one")

        session.closeReplyFocus()
        XCTAssertFalse(session.isReplyFocusPresented)
        XCTAssertEqual(session.replyTarget, target, "the chip stays armed")
        XCTAssertEqual(session.draft, "book that one", "the draft returns with it")

        session.reopenReplyFocus()
        XCTAssertTrue(session.isReplyFocusPresented)
        XCTAssertEqual(session.draft, "book that one", "reopening restores the draft")

        session.clearReplyTarget()
        XCTAssertNil(session.replyTarget)
        XCTAssertFalse(session.isReplyFocusPresented)
    }

    func testASendFromTheLayerCarriesTheSameReplyTo() async throws {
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
        XCTAssertNil(session.replyTarget)
        XCTAssertFalse(session.isReplyFocusPresented, "the send closes the layer")
    }
}
