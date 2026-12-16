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

    /// Task 626: a card's fetched picture decodes and maps to its
    /// media id; an unknown kind, a malformed image, an id with a
    /// path in it and an id that is not a UUID degrade to the letter
    /// tile, never to a failed message.
    func testACardPictureDecodesAndMapsToItsMediaID() throws {
        let json = """
            {"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"chat",
             "role":"assistant","text":"shoes","created_at":"2026-12-11T15:00:00+00:00",
             "items_schema":1,"items":[{"id":"call_1","type":"cards","fallback":"x",
             "cards":[
               {"title":"A","subtitle":"Shop","price":"","url":"https://shop.example/1",
                "image":{"kind":"media","id":"123E4567-E89B-12D3-A456-426614174000"}},
               {"title":"B","subtitle":"Shop","price":"","url":"https://shop.example/2",
                "image":{"kind":"hologram","id":"123e4567-e89b-12d3-a456-426614174000"}},
               {"title":"C","subtitle":"Shop","price":"","url":"https://shop.example/3",
                "image":{"kind":"media","id":"../secret"}},
               {"title":"D","subtitle":"Shop","price":"","url":"https://shop.example/4",
                "image":"not an object"},
               {"title":"E","subtitle":"Shop","price":"","url":"https://shop.example/5",
                "image":null},
               {"title":"F","subtitle":"Shop","price":"","url":"https://shop.example/6",
                "image":{"kind":"media","id":"abc123"}}
             ]}]}
            """
        let stored = try JSONDecoder().decode(MessageOut.self, from: Data(json.utf8))
        let mapped = try chatMessage(from: stored)
        let cards = try XCTUnwrap(mapped.cardLists.first?.cards)
        XCTAssertEqual(
            cards.map(\.imageID),
            ["123e4567-e89b-12d3-a456-426614174000", nil, nil, nil, nil, nil])
    }

    func testACardWithoutAPriceOrSubtitleStillDraws() {
        let card = RichCard(
            id: "call_z:https://shop.example/3",
            title: "Nintendo Switch 2",
            subtitle: "",
            price: "",
            url: URL(string: "https://shop.example/3")!
        )
        // Task 882: no letter; a card with no price draws the link icon.
        XCTAssertEqual(card.kind, .link)
    }
}
