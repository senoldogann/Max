import CoreGraphics
import XCTest

@testable import MaxKit

/// The Mac's sideways card row steps one card per arrow and stops at both
/// ends. Found in review of PR #540 (task 627): the arrow keys kept moving the
/// stored position past the last reachable card, so it drifted away from the
/// row on screen and the next steps back moved nothing.
final class CardRowStepTests: XCTestCase {

    /// Six 196 pt cards, 12 pt apart, in a 720 pt column: three and a bit
    /// show, and the row scrolls 516 pt.
    private let pitch: CGFloat = 196 + 12
    private var sixCards: CardRowStep {
        CardRowStep(cardCount: 6, maxOffset: 6 * 196 + 5 * 12 - 720, pitch: pitch)
    }

    func testTheLastReachableLeadingCardEndsTheRow() {
        // 516 / 208 ≈ 2.5: card 3 at the leading edge is past the end, so
        // the scroll view stops there and that step reaches the end.
        XCTAssertEqual(sixCards.lastLeading, 3)
    }

    func testStepsForwardStopAtTheEnd() {
        var index = 0
        for _ in 0..<10 { index = sixCards.target(from: index, step: 1) }
        XCTAssertEqual(index, 3)
    }

    func testStepsBackStopAtTheStart() {
        var index = 3
        for _ in 0..<10 { index = sixCards.target(from: index, step: -1) }
        XCTAssertEqual(index, 0)
    }

    func testOneStepBackFromTheEndMovesTheRow() {
        var index = 0
        for _ in 0..<10 { index = sixCards.target(from: index, step: 1) }
        XCTAssertEqual(sixCards.target(from: index, step: -1), 2)
    }

    func testADriftedPositionComesBackWithinTheEnds() {
        // A trackpad scroll can leave the last card as the stored position.
        XCTAssertEqual(sixCards.target(from: 5, step: -1), 2)
        XCTAssertEqual(sixCards.target(from: 5, step: 1), 3)
        XCTAssertEqual(sixCards.target(from: -2, step: -1), 0)
    }

    func testARowThatFitsDoesNotStep() {
        let fits = CardRowStep(cardCount: 3, maxOffset: 0, pitch: pitch)
        XCTAssertEqual(fits.lastLeading, 0)
        XCTAssertEqual(fits.target(from: 0, step: 1), 0)
        XCTAssertEqual(fits.target(from: 0, step: -1), 0)
    }

    func testAnExactEndHasNoEmptyStep() {
        // The row scrolls exactly two cards: card 2 is the last step.
        let exact = CardRowStep(cardCount: 5, maxOffset: 2 * pitch, pitch: pitch)
        XCTAssertEqual(exact.lastLeading, 2)
    }

    func testAnUnmeasuredRowStillStopsAtTheLastCard() {
        let unmeasured = CardRowStep(cardCount: 4, maxOffset: .infinity, pitch: pitch)
        XCTAssertEqual(unmeasured.target(from: 3, step: 1), 3)
        XCTAssertEqual(unmeasured.target(from: 0, step: -1), 0)
    }

    func testNoCardsStayAtZero() {
        let none = CardRowStep(cardCount: 0, maxOffset: 0, pitch: pitch)
        XCTAssertEqual(none.target(from: 0, step: 1), 0)
    }
}
