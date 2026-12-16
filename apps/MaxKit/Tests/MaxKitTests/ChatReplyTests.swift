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

    /// Found on the owner's iPhone (2026-12-16, task 790): the swipe held
    /// up the transcript's scroll. Only a clearly rightward, mostly
    /// horizontal pan away from the edge strip may begin it.
    func testOnlyARightwardHorizontalPanBeginsTheSwipe() {
        XCTAssertTrue(replySwipeBegins(startX: 100, velocity: CGSize(width: 300, height: 40)))
        // Vertical, steep, leftward, still, and from the back edge strip.
        XCTAssertFalse(replySwipeBegins(startX: 100, velocity: CGSize(width: 0, height: 500)))
        XCTAssertFalse(replySwipeBegins(startX: 100, velocity: CGSize(width: 140, height: -120)))
        XCTAssertFalse(replySwipeBegins(startX: 100, velocity: CGSize(width: -300, height: 0)))
        XCTAssertFalse(replySwipeBegins(startX: 100, velocity: .zero))
        XCTAssertFalse(replySwipeBegins(startX: 20, velocity: CGSize(width: 300, height: 0)))
        XCTAssertFalse(replySwipeBegins(startX: 31, velocity: CGSize(width: 200, height: 0)))
        XCTAssertTrue(replySwipeBegins(startX: 32, velocity: CGSize(width: 151, height: -100)))
        XCTAssertFalse(replySwipeBegins(startX: 32, velocity: CGSize(width: 150, height: 100)))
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
