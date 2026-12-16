import XCTest
@testable import MaxKit

/// The drawer row's swipe to delete: the begin decision that keeps the
/// drawer's scroll a scroll, and where the row settles when the finger lifts.
final class DrawerSwipeTests: XCTestCase {

    /// Found on the owner's iPhone (2026-12-16): a drag on scroll content
    /// held up the scroll; a mostly vertical pan must fail the swipe at once.
    func testAMostlyVerticalPanStaysTheScroll() {
        XCTAssertFalse(DrawerSwipe.beginsSwipe(velocity: CGSize(width: -140, height: 120)))
        XCTAssertFalse(DrawerSwipe.beginsSwipe(velocity: CGSize(width: 0, height: 0)))
    }

    func testAClearlySidewaysPanIsASwipeEitherWay() {
        XCTAssertTrue(DrawerSwipe.beginsSwipe(velocity: CGSize(width: -200, height: 40)))
        XCTAssertTrue(DrawerSwipe.beginsSwipe(velocity: CGSize(width: 200, height: -40)))
    }

    func testAFlickProjectsPastWhereTheFingerStopped() {
        XCTAssertEqual(DrawerSwipe.projectedWidth(width: -30, velocity: 0), -30)
        XCTAssertEqual(DrawerSwipe.projectedWidth(width: -30, velocity: -100), -79.9, accuracy: 0.01)
    }

    func testTheActionGrowsOnlyLeftAndNoFurtherThanItsWidth() {
        XCTAssertEqual(DrawerSwipe.revealedWidth(isRevealed: false, dragWidth: 40), 0)
        XCTAssertEqual(DrawerSwipe.revealedWidth(isRevealed: false, dragWidth: -30), 30)
        XCTAssertEqual(
            DrawerSwipe.revealedWidth(isRevealed: false, dragWidth: -400),
            DrawerSwipe.deleteButtonWidth
        )
        XCTAssertEqual(DrawerSwipe.revealedWidth(isRevealed: true, dragWidth: 30), 58)
    }

    /// The row keeps its leading edge: the action only ever takes width from
    /// the trailing end, so the row's text is never clipped at the left.
    func testTheRevealedWidthIsNeverNegative() {
        XCTAssertEqual(DrawerSwipe.revealedWidth(isRevealed: false, dragWidth: 0), 0)
        XCTAssertEqual(DrawerSwipe.revealedWidth(isRevealed: true, dragWidth: 400), 0)
    }

    func testDeleteStaysRevealedOnlyPastHalfTheButton() {
        XCTAssertFalse(DrawerSwipe.revealsDelete(isRevealed: false, predictedWidth: -30))
        XCTAssertTrue(DrawerSwipe.revealsDelete(isRevealed: false, predictedWidth: -60))
        XCTAssertTrue(DrawerSwipe.revealsDelete(isRevealed: true, predictedWidth: 20))
        XCTAssertFalse(DrawerSwipe.revealsDelete(isRevealed: true, predictedWidth: 70))
    }
}
