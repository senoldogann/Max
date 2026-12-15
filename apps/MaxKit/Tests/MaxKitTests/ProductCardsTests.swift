import Foundation
import XCTest

@testable import MaxKit

/// Product cards, in-app links and the reply chip (task 642, the owner's
/// request after seeing another assistant app): the pure parts the views
/// and the send path rely on.
final class ProductCardsTests: XCTestCase {

    // MARK: - reply_to on the create body

    /// Task 642: a message that replies to nothing sends exactly the bytes
    /// it sent before replies existed, with no `reply_to` key at all.
    func testTheCreateBodyLeavesReplyToOutWhenThereIsNoTarget() throws {
        let object = try jsonObject(CreateMessageRequest(text: "Hello"))
        XCTAssertEqual(object.keys.sorted(), ["text"])
        XCTAssertEqual(object["text"] as? String, "Hello")
    }

    /// Task 642: a reply to a card sends `{message_id, item_id}` as
    /// `docs/rich-replies.md` "API" describes.
    func testTheCreateBodyCarriesTheCardTarget() throws {
        let body = CreateMessageRequest(
            text: "Buy this for me",
            replyTo: ReplyToIn(messageID: String(repeating: "b", count: 32), itemID: "call_01H8wr")
        )
        let object = try jsonObject(body)
        let replyTo = try XCTUnwrap(object["reply_to"] as? [String: Any])
        XCTAssertEqual(replyTo["message_id"] as? String, String(repeating: "b", count: 32))
        XCTAssertEqual(replyTo["item_id"] as? String, "call_01H8wr")
        XCTAssertEqual(replyTo.keys.sorted(), ["item_id", "message_id"])
    }

    /// Task 642: a target without an item leaves `item_id` out, never null.
    func testAMessageTargetLeavesItemIDOut() throws {
        let object = try jsonObject(ReplyToIn(messageID: "m", itemID: nil))
        XCTAssertEqual(object.keys.sorted(), ["message_id"])
    }

    /// Task 642: a target set in one chat never rides a message to another.
    func testATargetFromAnotherChatIsNotSent() {
        let target = ChatReplyTarget(
            conversationID: "chat-a",
            reply: ReplyToIn(messageID: "m", itemID: "i"),
            quote: ChatReplyQuote(isOwnerAuthor: false, snippet: "")
        )
        XCTAssertEqual(replyToField(target: target, conversationID: "chat-a"), target.reply)
        XCTAssertNil(replyToField(target: target, conversationID: "chat-b"))
        XCTAssertNil(replyToField(target: nil, conversationID: "chat-a"))
    }

    /// Task 642: the card sets the reply's engine id, the card entry's id
    /// and its place in the entry (task 275).
    func testACardTargetsItsReplyAndItsEntry() {
        let card = RichCard(
            id: "call_1:https://shop.example/1", title: "Lamp", subtitle: "Shop", price: "€49",
            url: URL(string: "https://shop.example/1")!, imageID: "media_1"
        )
        let list = CardList(id: "call_1", fallback: "", cards: [card], messageID: "abc")
        let target = cardReplyTarget(for: card, in: list, conversationID: "chat")
        XCTAssertEqual(target.reply, ReplyToIn(messageID: "abc", itemID: "call_1", optionID: "1"))
        XCTAssertEqual(target.quote.itemTitle, "Lamp")
        XCTAssertEqual(target.quote.itemPrice, "€49")
        XCTAssertEqual(target.quote.imageID, "media_1")
        XCTAssertEqual(replyChipTitle(target.quote), "Lamp · €49")
    }

    // MARK: - Decoding

    /// Task 642 (with task 641): `original_price` is optional, so a card
    /// from an older engine still decodes, and a set one reaches the card.
    func testOriginalPriceDecodesAsOptional() throws {
        let old = try decode(CardOut.self, #"{"title":"Lamp","subtitle":"","price":"€49","url":"https://a.example/"}"#)
        XCTAssertNil(old.originalPrice)
        XCTAssertNil(old.image)
        let discounted = try decode(
            CardOut.self,
            #"{"title":"Lamp","subtitle":"","price":"€39","url":"https://a.example/","original_price":"€49","image":{"kind":"media","id":"m1"}}"#
        )
        XCTAssertEqual(discounted.originalPrice, "€49")
        XCTAssertEqual(discounted.image?.id, "m1")
    }

    /// Task 642: the mapped card keeps the original price and the image id,
    /// and its list names the reply that carries it.
    func testTheMappedCardKeepsOriginalPriceAndItsReply() throws {
        var message = assistantMessage()
        message.itemsSchema = 1
        message.items = [
            MessageItemOut(
                id: "call_1", type: "cards", fallback: "",
                cards: [
                    CardOut(
                        title: "Lamp", subtitle: "Shop", price: "€39", url: "https://a.example/",
                        originalPrice: "€49", image: CardImageOut(id: "123e4567-e89b-12d3-a456-426614174000")
                    )
                ]
            )
        ]
        let list = try XCTUnwrap(chatMessage(from: message).cardLists.first)
        XCTAssertEqual(list.messageID, message.id)
        XCTAssertEqual(list.cards.first?.originalPrice, "€49")
        XCTAssertEqual(list.cards.first?.imageID, "123e4567-e89b-12d3-a456-426614174000")
    }

    /// Task 642: `reply_to` is optional on a stored message; an owner reply
    /// that carries one draws the quote, and one without draws none.
    func testReplyToDecodesAsOptionalAndBecomesTheQuote() throws {
        let id = String(repeating: "c", count: 32)
        let plain = try decode(MessageOut.self, ownerJSON(id: id, extra: ""))
        XCTAssertNil(plain.replyTo)
        XCTAssertNil(try chatMessage(from: plain).replyQuote)

        let reply = try decode(
            MessageOut.self,
            ownerJSON(
                id: id,
                extra: #","reply_to":{"message_id":"m","author":"assistant","snippet":"","item":{"title":"Lamp","price":"€39","image":{"kind":"media","id":"m1"}}}"#
            )
        )
        let quote = try XCTUnwrap(try chatMessage(from: reply).replyQuote)
        XCTAssertFalse(quote.isOwnerAuthor)
        XCTAssertEqual(quote.itemTitle, "Lamp")
        XCTAssertEqual(quote.itemPrice, "€39")
        XCTAssertEqual(quote.imageID, "m1")
        XCTAssertFalse(quote.deleted)
    }

    /// Task 642: a deleted original still draws a quote that says so.
    func testADeletedOriginalIsMarked() throws {
        let reply = try decode(
            MessageOut.self,
            ownerJSON(id: String(repeating: "d", count: 32), extra: #","reply_to":{"message_id":"m","deleted":true}"#)
        )
        XCTAssertEqual(try chatMessage(from: reply).replyQuote?.deleted, true)
    }

    /// Task 642: a journal entry written before replies has no target.
    func testAnOlderJournalEntryDecodesWithoutATarget() throws {
        let post = PendingChatSend(
            id: UUID(), conversationID: "chat", text: "Hi", date: Date(timeIntervalSince1970: 0),
            spokenLanguage: nil, dictated: false
        )
        var object = try jsonObject(post)
        object.removeValue(forKey: "replyTarget")
        let data = try JSONSerialization.data(withJSONObject: object)
        XCTAssertNil(try JSONDecoder().decode(PendingChatSend.self, from: data).replyTarget)
    }

    // MARK: - Link routing

    /// Task 642: only an `https` page with a host opens in the app.
    func testHTTPSLinksOpenInTheApp() throws {
        let url = try XCTUnwrap(URL(string: "https://shop.example/item?id=1"))
        XCTAssertEqual(LinkRoute(url), .inApp(url))
        let upper = try XCTUnwrap(URL(string: "HTTPS://shop.example/"))
        XCTAssertEqual(LinkRoute(upper), .inApp(upper))
    }

    /// Task 642: every other scheme keeps the system's behavior.
    func testOtherSchemesKeepTheSystemBehavior() throws {
        for text in ["http://shop.example/", "mailto:a@example.com", "tel:+905551112233", "max://chat/1", "https:///nohost"] {
            let url = try XCTUnwrap(URL(string: text), text)
            XCTAssertEqual(LinkRoute(url), .system, text)
        }
    }

    func testTheToolbarHostDropsWWW() {
        XCTAssertEqual(displayHost(of: URL(string: "https://www.shop.example/a")), "shop.example")
        XCTAssertEqual(displayHost(of: URL(string: "https://shop.example/a")), "shop.example")
        XCTAssertEqual(displayHost(of: nil), "")
    }

    // MARK: - Detail paging and Buy with Max

    func testDetailPagingStopsAtBothEnds() {
        XCTAssertEqual(cardDetailStep(from: 0, by: -1, count: 5), 0)
        XCTAssertEqual(cardDetailStep(from: 2, by: 1, count: 5), 3)
        XCTAssertEqual(cardDetailStep(from: 4, by: 1, count: 5), 4)
        XCTAssertEqual(cardDetailStep(from: 0, by: 1, count: 0), 0)
        XCTAssertEqual(CardDetailSelection(list: list(count: 3), index: 9).index, 2)
    }

    /// Task 642: Buy with Max sends at once only when nothing the owner
    /// wrote would be replaced.
    func testBuyWithMaxSendsOnlyFromAnEmptyComposer() {
        XCTAssertEqual(buyWithMaxAction(draft: "  ", isEditing: false, isReviewingPost: false), .sendNow)
        XCTAssertEqual(buyWithMaxAction(draft: "a note", isEditing: false, isReviewingPost: false), .putInComposer)
        XCTAssertEqual(buyWithMaxAction(draft: "", isEditing: true, isReviewingPost: false), .putInComposer)
        XCTAssertEqual(buyWithMaxAction(draft: "", isEditing: false, isReviewingPost: true), .putInComposer)
    }

    // MARK: - Helpers

    private func jsonObject<T: Encodable>(_ value: T) throws -> [String: Any] {
        let data = try JSONEncoder().encode(value)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    private func ownerJSON(id: String, extra: String) -> String {
        #"{"id":"\#(id)","conversation_id":"chat","role":"user","text":"This one","created_at":"2026-12-15T03:00:00+00:00","failure":null\#(extra)}"#
    }

    private func assistantMessage() -> MessageOut {
        MessageOut(
            id: String(repeating: "a", count: 32), conversationID: "chat", role: "assistant",
            text: "", createdAt: "2026-12-15T03:00:00+00:00", failure: nil
        )
    }

    private func list(count: Int) -> CardList {
        let cards = (0..<count).map { index in
            RichCard(
                id: "c\(index)", title: "Card \(index)", subtitle: "", price: "",
                url: URL(string: "https://a.example/\(index)")!
            )
        }
        return CardList(id: "call", fallback: "", cards: cards)
    }
}
