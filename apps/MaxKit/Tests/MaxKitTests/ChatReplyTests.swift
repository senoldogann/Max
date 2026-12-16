import Foundation
import XCTest

@testable import MaxKit

/// Replying to a whole message (task 275): the swipe geometry, the
/// target a message sets, and the card place #566 left unsent.
final class ChatReplyTests: XCTestCase {

    func testTheSwipeIgnoresTheBackGestureEdgeAndVerticalDrags() {
        XCTAssertEqual(replySwipePull(startX: 10, width: 80, height: 0), 0)
        XCTAssertEqual(replySwipePull(startX: 100, width: 30, height: 40), 0)
        XCTAssertEqual(replySwipePull(startX: 100, width: -80, height: 0), 0)
    }

    /// Task 790: only a clearly rightward swipe away from the back edge
    /// may begin, even if the finger pauses and instantaneous velocity is zero.
    func testOnlyARightwardHorizontalTranslationBeginsTheSwipe() {
        func begins(_ x: CGFloat, _ width: CGFloat, _ height: CGFloat) -> Bool {
            replySwipeBegins(.init(startX: x, translation: CGSize(width: width, height: height), velocity: .zero))
        }
        XCTAssertTrue(begins(100, 30, 4))
        XCTAssertFalse(begins(100, 0, 50))
        XCTAssertFalse(begins(100, 14, -12))
        XCTAssertFalse(begins(100, -30, 0))
        XCTAssertFalse(begins(100, 0, 0))
        XCTAssertFalse(begins(20, 30, 0))
        XCTAssertFalse(begins(31, 20, 0))
        XCTAssertTrue(begins(32, 151, -100))
        XCTAssertFalse(begins(32, 150, 100))
    }

    /// The interrupted pan in task 790's first draft could send a reply
    /// action from its last changed sample even though the finger never lifted.
    func testReplyUsesTheReleasePointAndNeverArmsOnCancellation() {
        let end = HorizontalPanUpdate(
            startX: 80, translation: CGSize(width: 44, height: 2), velocity: .zero
        )
        XCTAssertTrue(replySwipeArmed(replySwipePull(end)))
        XCTAssertFalse(replySwipeArmed(replySwipePull(nil)))
    }

    func testTheSwipeArmsPast44PointsOfTravelAndRubberBands() {
        XCTAssertFalse(replySwipeArmed(replySwipePull(startX: 100, width: 43, height: 0)))
        XCTAssertTrue(replySwipeArmed(replySwipePull(startX: 100, width: 44, height: 0)))
        XCTAssertLessThan(replySwipePull(startX: 100, width: 400, height: 0), 72)
    }

    func testAMessageTargetNamesTheMessageAloneAndQuotesItsSnippet() {
        let id = UUID()
        let message = ChatMessage(
            id: id, role: .assistant, text: "First line\n  second   line",
            date: .now, failure: nil
        )
        let target = messageReplyTarget(for: message, conversationID: "chat")
        XCTAssertEqual(
            target.reply, ReplyToIn(messageID: engineMessageID(id), itemID: nil)
        )
        XCTAssertEqual(target.quote.snippet, "First line second line")
        XCTAssertFalse(target.quote.isOwnerAuthor)
    }

    func testTheQuoteKeepsItsTextButDisplaysAPlainPreview() {
        let quote = chatReplyQuote(
            from: ReplyToOut(messageID: engineMessageID(UUID()), author: "max", snippet: "**Hi**")
        )
        XCTAssertEqual(replyChipTitle(quote), "Hi")
        XCTAssertEqual(quote.snippet, "**Hi**")
    }

    func testTheSnippetFoldsAndCutsAt160Characters() {
        let snippet = replySnippet(String(repeating: "word ", count: 60))
        XCTAssertEqual(snippet.count, 160)
        XCTAssertTrue(snippet.hasSuffix("…"))
    }

    /// The quote names its original, so a tap can scroll to it; a
    /// journal written before targetID existed decodes with none.
    func testTheQuoteNamesItsOriginal() throws {
        let id = UUID()
        let quote = chatReplyQuote(
            from: ReplyToOut(messageID: engineMessageID(id), author: "max", snippet: "Hi")
        )
        XCTAssertEqual(quote.targetID, id)
        let old = try JSONDecoder().decode(
            ChatReplyQuote.self,
            from: Data(#"{"isOwnerAuthor":false,"snippet":"Hi","initial":"H","deleted":false}"#.utf8)
        )
        XCTAssertNil(old.targetID)
        // Task 890: the old journal's letter is ignored and no kind was
        // stored, so the thumbnail falls back to what the price proves.
        XCTAssertNil(old.itemKind)
        XCTAssertEqual(old.cardKind, .link)
    }

    /// Task 890: the chip's thumbnail needs the card's picture and kind,
    /// so the target's quote carries both; a place card keeps its pin.
    func testACardTargetQuotesThePictureAndKindForTheThumbnail() {
        let card = RichCard(
            id: "c", title: "Cafe", subtitle: "Maps", price: "",
            url: URL(string: "https://maps.apple.com/?q=cafe")!,
            imageID: "11111111-1111-1111-1111-111111111111"
        )
        let list = CardList(id: "call_1", fallback: "", cards: [card], messageID: "abc")
        let quote = cardReplyTarget(for: card, in: list, conversationID: "chat").quote
        XCTAssertEqual(quote.imageID, card.imageID)
        XCTAssertEqual(quote.cardKind, .place)
        // The thumbnail's picture choice is the shared rule: a loaded
        // photo fills it, never a letter in any state.
        XCTAssertEqual(
            CardPictureContent(hasImage: quote.imageID != nil,
                               load: .loaded(width: 512, height: 384), kind: quote.cardKind),
            .photo)
        XCTAssertEqual(
            CardPictureContent(hasImage: false, load: .pending, kind: quote.cardKind),
            .kindIcon(.place))
    }

    /// Task 890: a stored reply's quote resolves its kind from the
    /// engine item's price and link, and its picture id; a place card
    /// with no picture keeps its pin.
    func testAStoredQuoteResolvesKindAndPictureFromTheEngineItem() throws {
        let priced = chatReplyQuote(from: ReplyToOut(
            messageID: engineMessageID(UUID()), author: "max",
            item: ReplyItemOut(
                title: "Shoe", price: "", originalPrice: "€90",
                image: CardImageOut(id: "11111111-1111-1111-1111-111111111111"))))
        XCTAssertEqual(priced.cardKind, .product)
        XCTAssertEqual(priced.imageID, "11111111-1111-1111-1111-111111111111")
        let place = chatReplyQuote(from: ReplyToOut(
            messageID: engineMessageID(UUID()), author: "max",
            item: ReplyItemOut(
                title: "Cafe", price: "", url: "https://maps.apple.com/?q=cafe")))
        XCTAssertEqual(place.cardKind, .place)
        XCTAssertNil(place.imageID)
        let plain = chatReplyQuote(from: ReplyToOut(
            messageID: engineMessageID(UUID()), author: "max",
            item: ReplyItemOut(title: "Page")))
        XCTAssertEqual(plain.cardKind, .link)
        XCTAssertNil(plain.imageID)
        // The engine spells it `original_price` on the wire, and the
        // card's link rides as `url` (task 890 slice 2).
        let wire = try JSONDecoder().decode(
            ReplyItemOut.self,
            from: Data(
                #"{"title":"Shoe","original_price":"€90","url":"https://shop.example/1"}"#.utf8))
        XCTAssertEqual(wire.originalPrice, "€90")
        XCTAssertEqual(wire.url, "https://shop.example/1")
    }

    /// Task 921 (release blocker): a journal written by this build —
    /// one pending quoted reply and one ordinary entry — decodes with
    /// the stable app's shapes, whose quote requires `initial` and
    /// knows no `itemKind`. On the code before the fix the quoted
    /// entry throws `keyNotFound(initial)`, which aborted the stable
    /// store's whole journal load after a rollback.
    func testAPendingQuotedReplyStaysReadableByTheStableApp() throws {
        // The stable shapes, exactly as its decoder sees them.
        struct StableQuote: Decodable {
            let isOwnerAuthor: Bool
            let snippet: String
            let itemTitle: String?
            let itemPrice: String?
            let imageID: String?
            let initial: String
            let deleted: Bool
            let targetID: UUID?
        }
        struct StableTarget: Decodable {
            let conversationID: String
            let quote: StableQuote
        }
        struct StableSend: Decodable {
            let id: UUID
            let conversationID: String
            let text: String
            let dictated: Bool
            let replyTarget: StableTarget?
        }
        let quoted = PendingChatSend(
            id: UUID(), conversationID: "chat", text: "and this one?",
            date: Date(timeIntervalSince1970: 1_700_000_000),
            spokenLanguage: nil, dictated: false,
            replyTarget: ChatReplyTarget(
                conversationID: "chat",
                reply: ReplyToIn(messageID: "abc", itemID: "call_1", optionID: "1"),
                quote: ChatReplyQuote(
                    isOwnerAuthor: false, snippet: "", itemTitle: "Cafe",
                    itemKind: CardKind.place.storedName
                )
            )
        )
        let ordinary = PendingChatSend(
            id: UUID(), conversationID: "chat", text: "hello",
            date: Date(timeIntervalSince1970: 1_700_000_060),
            spokenLanguage: nil, dictated: false
        )
        let journal = [quoted, ordinary]
        let decoded = try journal.map {
            try JSONDecoder().decode(
                StableSend.self, from: JSONEncoder().encode($0)
            )
        }
        XCTAssertEqual(decoded.map(\.id), journal.map(\.id))
        XCTAssertEqual(decoded[0].replyTarget?.quote.initial, "C")
        XCTAssertEqual(decoded[0].replyTarget?.quote.itemTitle, "Cafe")
        XCTAssertNil(decoded[1].replyTarget)
        // This build still reads its own journal back unchanged.
        let reread = try journal.map {
            try JSONDecoder().decode(
                PendingChatSend.self, from: JSONEncoder().encode($0)
            )
        }
        XCTAssertEqual(reread, journal)
    }

    /// Regression for #566 (task 275): card 2 of 3 encodes `option_id` 2.
    func testACardReplyEncodesItsPlaceInTheList() throws {
        let cards = (1...3).map { place in
            RichCard(
                id: "call_1:https://shop.example/\(place)", title: "Card \(place)",
                subtitle: "Shop", price: "€\(place)",
                url: URL(string: "https://shop.example/\(place)")!, place: place
            )
        }
        let list = CardList(id: "call_1", fallback: "", cards: cards, messageID: "abc")
        let target = cardReplyTarget(for: cards[1], in: list, conversationID: "chat")
        XCTAssertEqual(target.reply.optionID, "2")
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(
                with: JSONEncoder().encode(target.reply)
            ) as? [String: Any]
        )
        XCTAssertEqual(object["option_id"] as? String, "2")
        XCTAssertEqual(object["item_id"] as? String, "call_1")
    }
}
