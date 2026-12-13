import Foundation
import XCTest
@testable import MaxKit

/// Rich replies v1: the items envelope into the chat's card lists.
final class CardListTests: XCTestCase {

    private func message(
        text: String, schema: Int?, items: [MessageItemOut]?
    ) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "a", count: 32),
            conversationID: "chat",
            role: "assistant",
            text: text,
            createdAt: "2026-12-11T15:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = schema
        message.items = items
        return message
    }

    private func cardsItem(
        id: String = "call_01H8wr", url: String = "https://shop.example/1"
    ) -> MessageItemOut {
        MessageItemOut(
            id: id,
            type: "cards",
            fallback: "Sony WH-1000XM5 — Sony — 12.999 TL — \(url)",
            cards: [
                CardOut(title: "Sony WH-1000XM5", subtitle: "Sony", price: "12.999 TL", url: url)
            ]
        )
    }

    func testCardsMapAndThePlainFallbackLinesAreDropped() throws {
        let fallback = "Sony WH-1000XM5 — Sony — 12.999 TL — https://shop.example/1"
        let stored = message(
            text: "Here is one option.\n\n\(fallback)", schema: 1, items: [cardsItem()]
        )
        let mapped = try chatMessage(from: stored)
        XCTAssertEqual(mapped.text, "Here is one option.")
        XCTAssertEqual(mapped.cardLists.count, 1)
        XCTAssertEqual(mapped.cardLists.first?.cards.first?.title, "Sony WH-1000XM5")
        XCTAssertEqual(mapped.cardLists.first?.cards.first?.url.absoluteString, "https://shop.example/1")
    }

    func testANewerEnvelopeDrawsTheTextOnly() throws {
        let stored = message(text: "Plain words.", schema: 2, items: [cardsItem()])
        let mapped = try chatMessage(from: stored)
        XCTAssertTrue(mapped.cardLists.isEmpty)
        XCTAssertEqual(mapped.text, "Plain words.")
    }

    func testAPlainMessageHasNoCards() throws {
        let mapped = try chatMessage(from: message(text: "Hello.", schema: nil, items: nil))
        XCTAssertTrue(mapped.cardLists.isEmpty)
    }

    func testAnUnknownTypeAndANonHTTPSLinkAreDropped() throws {
        let unknown = MessageItemOut(id: "call_x", type: "question", fallback: "A question")
        let insecure = cardsItem(id: "call_y", url: "http://shop.example/2")
        let stored = message(text: "Words.", schema: 1, items: [unknown, insecure])
        let mapped = try chatMessage(from: stored)
        XCTAssertTrue(mapped.cardLists.isEmpty)
        XCTAssertEqual(mapped.text, "Words.")
    }

    func testACardWithoutAPriceOrSubtitleStillDraws() {
        let card = RichCard(
            id: "call_z:https://shop.example/3",
            title: "Nintendo Switch 2",
            subtitle: "",
            price: "",
            url: URL(string: "https://shop.example/3")!
        )
        XCTAssertEqual(card.initial, "N")
    }
}
