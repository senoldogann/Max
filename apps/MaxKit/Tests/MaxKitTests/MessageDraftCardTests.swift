import Foundation
import XCTest
@testable import MaxKit

/// Task 866: message draft items into chat cards and the draft action answers.
final class MessageDraftCardTests: XCTestCase {

    private func message(schema: Int?, items: [MessageItemOut]?) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "c", count: 32),
            conversationID: "chat",
            role: "assistant",
            text: "Saved.\n\nMessage draft saved.",
            createdAt: "2026-12-16T12:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = schema
        message.items = items
        return message
    }

    private let fallback = "Message draft saved."

    func testADraftMapsToACardAndDropsItsFallback() throws {
        let item = MessageItemOut(
            id: "draft-1", type: "message_draft", fallback: fallback,
            to: ["+15551234567"], preview: "See you at six."
        )
        let mapped = try chatMessage(from: message(schema: 1, items: [item]))
        XCTAssertEqual(mapped.text, "Saved.")
        let card = try XCTUnwrap(mapped.messageDraftCards.first)
        XCTAssertEqual(card.id, "draft-1")
        XCTAssertEqual(card.recipient, "+15551234567")
        XCTAssertEqual(card.preview, "See you at six.")
        XCTAssertEqual(card.fallback, fallback)
    }

    func testAnUnknownEnvelopeAndAnotherItemTypeDrawNoDraft() throws {
        let mail = MessageItemOut(
            id: "mail-1", type: "mail_draft", fallback: "f",
            subject: "Lunch", to: ["a@b.c"], preview: "Noon?", messageID: "m@x"
        )
        let newer = try chatMessage(from: message(schema: 2, items: [mail]))
        XCTAssertTrue(newer.messageDraftCards.isEmpty)
        XCTAssertEqual(newer.messageDraftCards.count, 0)
        let unknown = try chatMessage(
            from: message(schema: 1, items: [MessageItemOut(id: "q", type: "other", fallback: "f")])
        )
        XCTAssertTrue(unknown.messageDraftCards.isEmpty)
    }

    func testTheWireRecipientIsAListAndTheActionAnswerDecodes() throws {
        let itemJSON = #"{"id":"draft-1","type":"message_draft","fallback":"f","to":["+15551234567"],"preview":"Hi"}"#
        let item = try JSONDecoder().decode(MessageItemOut.self, from: Data(itemJSON.utf8))
        XCTAssertEqual(item.to, ["+15551234567"])
        let outJSON = #"{"id":"draft-1","to":"+15551234567","text":"Edited","status":"sent"}"#
        let out = try JSONDecoder().decode(MessageDraftOut.self, from: Data(outJSON.utf8))
        XCTAssertEqual(out.to, "+15551234567")
        XCTAssertEqual(out.status, .sent)
        XCTAssertEqual(MessageDraftStatus(rawValue: "discarded"), .discarded)
        let future = MessageDraftStatus(rawValue: "scheduled")
        XCTAssertTrue(future.isUnknown)
        XCTAssertEqual(future.rawValue, "scheduled")
    }
}
