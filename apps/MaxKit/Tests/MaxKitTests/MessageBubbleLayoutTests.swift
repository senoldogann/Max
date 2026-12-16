import XCTest
@testable import MaxKit

/// Bubble styles and the cards' own block (task 805), asserted on
/// layout state, never on visible words; the drawn blocks carry the
/// `chat-cards-block` / `appearance-message-bubbles-*` identifiers.
final class MessageBubbleLayoutTests: XCTestCase {

    /// Mine only bubbles the owner alone, All both, None neither; the
    /// cards are their own block under the text in every style.
    func testLayoutForEveryStyleAndSide() {
        let expected: [(MessageBubbleStyle, Bool, Bool, Bool)] = [
            // style, isOwner, drawsTextBubble, textTakesColumnWidth
            (.onlyMine, true, true, false),
            (.onlyMine, false, false, true),
            (.all, true, true, false),
            (.all, false, true, false),
            (.none, true, false, false),
            (.none, false, false, true),
        ]
        for (style, isOwner, draws, column) in expected {
            let layout = MessageBubbleLayout(style: style, isOwner: isOwner)
            XCTAssertEqual(layout.drawsTextBubble, draws, "\(style) owner=\(isOwner)")
            XCTAssertEqual(layout.textTakesColumnWidth, column, "\(style) owner=\(isOwner)")
            XCTAssertEqual(layout.cardsPlacement, .ownBlockUnderText, "\(style) owner=\(isOwner)")
            // Task 903: the owner's photos are tiles above the bubble
            // in every style; a reply's pictures ride with its text.
            XCTAssertEqual(
                layout.photoPlacement,
                isOwner ? .ownTilesAboveText : .ridesWithText,
                "\(style) owner=\(isOwner)"
            )
        }
    }

    /// The assistant's All bubble is radius 20 with 10/14 padding; the
    /// owner's keeps 16/12; plain text has no bubble padding.
    func testBubbleMetrics() {
        let assistant = MessageBubbleLayout(style: .all, isOwner: false)
        XCTAssertEqual(assistant.bubbleRadius, 20)
        XCTAssertEqual(assistant.bubbleHorizontalPadding, 14)
        XCTAssertEqual(assistant.bubbleVerticalPadding, 10)

        let owner = MessageBubbleLayout(style: .onlyMine, isOwner: true)
        XCTAssertEqual(owner.bubbleHorizontalPadding, 16)
        XCTAssertEqual(owner.bubbleVerticalPadding, 12)

        let plain = MessageBubbleLayout(style: .none, isOwner: true)
        XCTAssertEqual(plain.bubbleHorizontalPadding, 0)
        XCTAssertEqual(plain.bubbleVerticalPadding, 0)
    }

    /// The cards block has content exactly when cards are carried.
    func testCardsBlockContent() {
        var message = ChatMessage(
            id: UUID(), role: .assistant, text: "Here",
            date: Date(timeIntervalSince1970: 0), failure: nil
        )
        XCTAssertFalse(block(for: message).hasContent)

        let card = RichCard(
            id: "call_1:https://shop.example/1", title: "Lamp", subtitle: "Shop", price: "€49",
            url: URL(string: "https://shop.example/1")!
        )
        message.cardLists = [CardList(id: "call_1", fallback: "", cards: [card])]
        XCTAssertTrue(block(for: message).hasContent)
    }

    /// Task 903: a photo-only owner message is its tiles alone, with
    /// no text block (no empty bubble); with text both draw, and a
    /// reply's picture keeps its text block.
    @MainActor
    func testPhotoOnlyOwnerMessageHasNoTextBlock() {
        var photoOnly = ChatMessage(
            id: UUID(), role: .owner, text: "",
            date: Date(timeIntervalSince1970: 0), failure: nil
        )
        photoOnly.pictures = [ChatPicture(id: "p1", name: "photo.png", width: 800, height: 600)]
        XCTAssertTrue(MessageBubble(photoOnly).hasPhotoTiles)
        XCTAssertFalse(MessageBubble(photoOnly).hasTextBlock)

        var withText = ChatMessage(
            id: photoOnly.id, role: .owner, text: "Bu ne",
            date: photoOnly.date, failure: nil
        )
        withText.pictures = photoOnly.pictures
        XCTAssertTrue(MessageBubble(withText).hasPhotoTiles)
        XCTAssertTrue(MessageBubble(withText).hasTextBlock)

        var reply = ChatMessage(
            id: UUID(), role: .assistant, text: "",
            date: Date(timeIntervalSince1970: 0), failure: nil
        )
        reply.pictures = photoOnly.pictures
        XCTAssertFalse(MessageBubble(reply).hasPhotoTiles)
        XCTAssertTrue(MessageBubble(reply).hasTextBlock)
    }

    private func block(for message: ChatMessage) -> MessageCardsBlock {
        MessageCardsBlock(
            message: message, cardImages: nil,
            numberedQuestionID: nil, canActOnDrafts: false,
            onChooseQuestion: { _, _ in },
            onMessageDraftAction: { _, _ in throw CancellationError() }
        )
    }
}
