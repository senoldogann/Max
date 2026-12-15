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
