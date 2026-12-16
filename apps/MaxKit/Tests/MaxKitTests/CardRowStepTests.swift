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

/// The row's soft edges and whole-card rest (task 851). Found on the Mac
/// in the owner's 2026-12-16 screenshot: the next card ended in a hard
/// vertical cut at the scroll view's bounds, and a trackpad scroll could
/// leave a card sliced at rest. The fade state is asserted here, through
/// the pure state the mask draws from, never through visible words.
final class CardRowFadeTests: XCTestCase {

    func testAtTheStartOnlyTheTrailingEdgeFades() {
        let fade = CardRowFade(atStart: true, atEnd: false)
        XCTAssertFalse(fade.leading)
        XCTAssertTrue(fade.trailing)
    }

    func testInTheMiddleBothEdgesFade() {
        let fade = CardRowFade(atStart: false, atEnd: false)
        XCTAssertTrue(fade.leading)
        XCTAssertTrue(fade.trailing)
    }

    func testAtTheEndOnlyTheLeadingEdgeFades() {
        let fade = CardRowFade(atStart: false, atEnd: true)
        XCTAssertTrue(fade.leading)
        XCTAssertFalse(fade.trailing)
    }

    func testARowThatFitsNeverFades() {
        let fade = CardRowFade(atStart: true, atEnd: true)
        XCTAssertFalse(fade.leading)
        XCTAssertFalse(fade.trailing)
        XCTAssertEqual(fade.stops(rowWidth: 720).map(\.opacity), [1, 1])
    }

    func testTheFadeReachesSolidTwentyFourPointsIn() {
        // A 480 pt row: 24 pt is a twentieth of it, at both ends.
        let stops = CardRowFade(atStart: false, atEnd: false).stops(rowWidth: 480)
        XCTAssertEqual(stops.map(\.location), [0, 0.05, 0.95, 1])
        XCTAssertEqual(stops.map(\.opacity), [0, 1, 1, 0])
    }

    func testTheIPhoneLeadingEdgeNeverFades() {
        let fade = CardRowFade(atStart: false, atEnd: false, leadingAllowed: false)
        XCTAssertFalse(fade.leading)
        XCTAssertTrue(fade.trailing)
    }

    func testAFadeRampsInWithItsStrength() {
        let fade = CardRowFade(
            atStart: false, atEnd: false, leadingStrength: 0.5, trailingStrength: 0.25)
        XCTAssertEqual(fade.stops(rowWidth: 480).map(\.opacity), [0.5, 1, 1, 0.75])
    }

    func testAnUnmeasuredRowDrawsSolid() {
        let stops = CardRowFade(atStart: false, atEnd: false).stops(rowWidth: 0)
        XCTAssertEqual(stops.map(\.opacity), [1, 1])
    }
}

/// The Mac row's whole-card rest offsets (task 851).
final class CardRowSnapTests: XCTestCase {

    /// Six 196 pt cards, 12 pt apart, in a 720 pt column with the
    /// arrows' 52 pt side margins: pitch 208, the row scrolls
    /// 2 * 52 + 6 * 196 + 5 * 12 - 720 = 620 pt.
    private let pitch: CGFloat = 208
    private let maxOffset: CGFloat = 620

    private func snapped(_ offset: CGFloat) -> CGFloat {
        CardRowSnap.snapped(offset: offset, pitch: pitch, maxOffset: maxOffset)
    }

    func testARestBetweenCardsSettlesOnTheNearestWholeCard() {
        XCTAssertEqual(snapped(60), 0)
        XCTAssertEqual(snapped(160), 208)
        XCTAssertEqual(snapped(208), 208)
        XCTAssertEqual(snapped(300), 208)
        XCTAssertEqual(snapped(340), 416)
        XCTAssertEqual(snapped(500), 416)
    }

    func testTheEndIsARestEvenThoughItIsNotAWholePitch() {
        XCTAssertEqual(snapped(620), 620)
        // Past 518 the end is nearer than card 2's pitch, so the last
        // cards come fully into view instead of stopping a slice short.
        XCTAssertEqual(snapped(560), 620)
    }

    func testOffsetsPastEitherEndClamp() {
        XCTAssertEqual(snapped(-40), 0)
        XCTAssertEqual(snapped(900), 620)
    }

    func testARowThatFitsRestsAtTheStart() {
        XCTAssertEqual(CardRowSnap.snapped(offset: 30, pitch: pitch, maxOffset: 0), 0)
    }
}
