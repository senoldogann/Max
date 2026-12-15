import Foundation
import XCTest
@testable import MaxKit

/// Task 612: mail draft and reply items into the chat's mail cards.
final class MailCardTests: XCTestCase {

    private func message(text: String, items: [MessageItemOut]) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "b", count: 32),
            conversationID: "chat",
            role: "assistant",
            text: text,
            createdAt: "2026-12-14T12:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = 1
        message.items = items
        return message
    }

    private let draftFallback = "Draft in Mail: Lunch — to a@b.example"

    private func draft(messageID: String? = "draft-1@mac") -> MessageItemOut {
        MessageItemOut(
            id: "call_1",
            type: "mail_draft",
            fallback: draftFallback,
            subject: "Lunch",
            to: ["a@b.example"],
            preview: "Noon?",
            messageID: messageID
        )
    }

    func testADraftMapsToACardThatOpensItInMail() throws {
        let mapped = try chatMessage(from: message(text: "Saved.\n\n\(draftFallback)", items: [draft()]))
        XCTAssertEqual(mapped.text, "Saved.")
        let card = try XCTUnwrap(mapped.mailCards.first)
        XCTAssertEqual(card.kind, .draft)
        XCTAssertEqual(card.recipients, ["a@b.example"])
        XCTAssertEqual(card.preview, "Noon?")
        XCTAssertEqual(card.url.absoluteString, "message://%3Cdraft-1@mac%3E")
    }

    func testADraftWithoutAnIDOpensMail() throws {
        let mapped = try chatMessage(from: message(text: draftFallback, items: [draft(messageID: nil)]))
        XCTAssertEqual(mapped.mailCards.first?.url.absoluteString, "message://")
    }

    func testAReplyNamesItsSenderAndNeedsAnID() throws {
        let reply = MessageItemOut(
            id: "mail_r1", type: "mail_reply", fallback: "A reply to your draft arrived in Mail.",
            subject: "Re: Lunch", sender: "s", messageID: "r1@y"
        )
        let orphan = MessageItemOut(id: "mail_r2", type: "mail_reply", fallback: "x")
        let mapped = try chatMessage(from: message(text: reply.fallback, items: [reply, orphan]))
        XCTAssertEqual(mapped.mailCards.map(\.kind), [.reply])
        XCTAssertEqual(mapped.mailCards.first?.sender, "s")
    }

    func testTheWireKeysDecode() throws {
        let json = #"{"id":"c","type":"mail_draft","fallback":"f","subject":"S","to":["a@b.c"],"preview":"p","message_id":"m@x"}"#
        let item = try JSONDecoder().decode(MessageItemOut.self, from: Data(json.utf8))
        XCTAssertEqual(item.messageID, "m@x")
        XCTAssertEqual(item.to, ["a@b.c"])
    }
}
