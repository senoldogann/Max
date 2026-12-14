import Foundation
import XCTest
@testable import MaxKit

/// The cold-connect pick: the owner's newest chat, never a scheduled run's
/// conversation, and the required `origin` on the wire.
final class MainChatTests: XCTestCase {

    func testNoConversationsPicksNothing() {
        XCTAssertNil(mainChatConversation(from: []))
    }

    func testOnlyScheduledConversationsPickNothing() {
        let scheduled = [
            conversation("s1", origin: .scheduled, lastMessageAt: "2026-12-10T10:00:00Z"),
            conversation("s2", origin: .scheduled, lastMessageAt: "2026-12-10T11:00:00Z"),
        ]
        XCTAssertNil(mainChatConversation(from: scheduled))
    }

    func testANewerScheduledConversationDoesNotWinOverTheOwnersChat() {
        let conversations = [
            conversation("scheduled", origin: .scheduled, lastMessageAt: "2026-12-10T11:00:00Z"),
            conversation("chat", origin: .chat, lastMessageAt: "2026-12-10T09:00:00Z"),
        ]
        XCTAssertEqual(mainChatConversation(from: conversations)?.id, "chat")
    }

    func testTheNewestChatWinsWhateverOrderTheyArriveIn() {
        let conversations = [
            conversation("older", origin: .chat, lastMessageAt: "2026-12-10T09:00:00Z"),
            conversation("newest", origin: .chat, lastMessageAt: "2026-12-10T11:00:00Z"),
            conversation("middle", origin: .chat, lastMessageAt: "2026-12-10T10:00:00Z"),
        ]
        XCTAssertEqual(mainChatConversation(from: conversations)?.id, "newest")
        XCTAssertEqual(mainChatConversation(from: conversations.reversed())?.id, "newest")
    }

    func testAChatWithNoMessagesCountsFromItsCreation() {
        let conversations = [
            conversation(
                "empty", origin: .chat, createdAt: "2026-12-10T11:00:00Z", lastMessageAt: nil
            ),
            conversation("used", origin: .chat, lastMessageAt: "2026-12-10T10:00:00Z"),
        ]
        XCTAssertEqual(mainChatConversation(from: conversations)?.id, "empty")
    }

    func testAnUnknownOriginDecodesAsUnknown() throws {
        let json = #"{"id": "c1", "title": null, "created_at": "2026-12-10T09:00:00Z", "origin": "idea", "title_kind": "literal"}"#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        XCTAssertEqual(conversation.origin, .unknown("idea"))
    }

    func testAMissingOriginThrows() {
        let json = #"{"id": "c1", "title": null, "created_at": "2026-12-10T09:00:00Z", "title_kind": "literal"}"#
        XCTAssertThrowsError(try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8)))
    }

    private func conversation(
        _ id: String,
        origin: ConversationOrigin,
        createdAt: String = "2026-12-10T08:00:00Z",
        lastMessageAt: String?
    ) -> ConversationOut {
        ConversationOut(
            id: id,
            title: nil,
            createdAt: createdAt,
            displayTitle: nil,
            lastMessageAt: lastMessageAt,
            preview: nil,
            pinned: false,
            approvalMode: nil,
            origin: origin,
            titleKind: .literal
        )
    }
}
