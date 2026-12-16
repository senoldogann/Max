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

    /// Task 683: the owner saw a grey letter box on every card, so a row
    /// with no image is compact text. Task 882: a row with any image gives
    /// every card the picture area, where a card without one draws its
    /// kind's outline icon instead of an empty top.
    func testARowWithoutImagesIsCompactAndARowWithOneHasPictures() {
        XCTAssertEqual(CardPictureLook(rowHasImage: false), .compact)
        XCTAssertEqual(CardPictureLook(rowHasImage: true), .picture)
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
