import XCTest
@testable import MaxKit

/// Task 275: replying to a message — the swipe geometry, the
/// snippet, the wire ids, and the journal round trip.
final class ChatReplyTests: XCTestCase {

    func testSwipePullIgnoresEdgeAndVerticalDrags() {
        XCTAssertEqual(replySwipePull(startX: 10, width: 80, height: 0), 0)
        XCTAssertEqual(replySwipePull(startX: 100, width: 30, height: 40), 0)
        XCTAssertEqual(replySwipePull(startX: 100, width: -50, height: 0), 0)
        XCTAssertGreaterThan(replySwipePull(startX: 100, width: 80, height: 10), 0)
    }

    func testSwipeArmsAtTheThreshold() {
        XCTAssertFalse(replySwipeArmed(replySwipePull(startX: 100, width: 30, height: 0)))
        XCTAssertTrue(replySwipeArmed(replySwipePull(startX: 100, width: 60, height: 0)))
    }

    func testSnippetFoldsAndCuts() {
        XCTAssertEqual(replySnippet("  one\n two  "), "one two")
        XCTAssertEqual(replySnippet(String(repeating: "x", count: 200)).count, 160)
    }

    func testTargetWireIds() {
        let id = UUID()
        let target = ChatReplyTarget(
            messageID: id, itemID: "call_1", cardURL: "https://a.example/2",
            authorIsOwner: false, snippet: "Second"
        )
        XCTAssertEqual(target.wire.messageID, engineMessageID(id))
        XCTAssertEqual(target.wire.itemID, "call_1")
        XCTAssertEqual(target.wire.cardURL, "https://a.example/2")
        XCTAssertNil(target.wire.optionID)
    }

    func testPendingSendKeepsItsReplyTarget() throws {
        let post = PendingChatSend(
            id: UUID(), conversationID: "c1", text: "this one", date: Date(),
            spokenLanguage: nil, dictated: false,
            replyTo: ChatReplyTarget(
                messageID: UUID(), authorIsOwner: false, snippet: "look"
            )
        )
        let decoded = try JSONDecoder().decode(
            PendingChatSend.self, from: JSONEncoder().encode(post)
        )
        XCTAssertEqual(decoded, post)
        XCTAssertTrue(
            decoded.repeats(
                conversationID: "c1", text: "this one", slash: nil, replyTo: post.replyTo
            )
        )
        XCTAssertFalse(
            decoded.repeats(conversationID: "c1", text: "this one", slash: nil, replyTo: nil)
        )
    }

    func testMessageOutDecodesADeletedQuote() throws {
        let json = """
            {"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"c1",
             "role":"user","text":"this one","created_at":"2026-12-15T00:00:00+00:00",
             "reply_to":{"message_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                         "snippet":"","deleted":true}}
            """
        let row = try JSONDecoder().decode(MessageOut.self, from: Data(json.utf8))
        XCTAssertEqual(row.replyTo?.deleted, true)
        let mapped = try chatMessage(from: row)
        XCTAssertEqual(mapped.reply?.deleted, true)
    }
}
