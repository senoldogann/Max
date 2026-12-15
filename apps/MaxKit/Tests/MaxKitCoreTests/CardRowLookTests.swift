import XCTest

@testable import MaxKitCore

/// Result cards draw as one full-width row or as a sideways row
/// (`docs/design/result-cards.md`, "Result cards"; task 627).
final class CardRowLookTests: XCTestCase {

    func testOneCardKeepsTheFullWidthRow() {
        XCTAssertEqual(CardRowLook(cardCount: 1), .singleRow)
    }

    func testNoCardsDrawTheFullWidthRow() {
        XCTAssertEqual(CardRowLook(cardCount: 0), .singleRow)
    }

    /// Task 683: the owner saw a grey letter box on every card. A card
    /// with no image has no picture area; only a row where some card has
    /// an image keeps the top area, empty, so heights stay equal.
    func testACardWithoutAnImageInAnImagelessRowIsCompactText() {
        XCTAssertEqual(CardPictureLook(hasImage: false, rowHasImage: false), .none)
    }

    func testACardWithoutAnImageInAMixedRowKeepsAnEmptyTop() {
        XCTAssertEqual(CardPictureLook(hasImage: false, rowHasImage: true), .emptyTop)
    }

    func testACardWithAnImageKeepsItsPicture() {
        XCTAssertEqual(CardPictureLook(hasImage: true, rowHasImage: true), .picture)
        XCTAssertEqual(CardPictureLook(hasImage: true, rowHasImage: false), .picture)
    }

    func testTwoOrMoreCardsDrawTheSidewaysRow() {
        for count in [2, 3, 4, 20] {
            XCTAssertEqual(
                CardRowLook(cardCount: count),
                .slider,
                "\(count) cards should scroll sideways"
            )
        }
    }
}
