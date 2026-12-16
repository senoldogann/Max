import XCTest
@testable import MaxKit

/// The drawer row's swipe to delete: the axis lock that keeps the drawer's
/// scroll a scroll, and where the row settles when the finger lifts.
final class DrawerSwipeTests: XCTestCase {

    func testAMostlyVerticalFirstMoveIsTheScroll() {
        XCTAssertEqual(
            DrawerSwipe.axis(locked: .undecided, translationWidth: -14, translationHeight: 12),
            .vertical
        )
    }

    func testAClearlyHorizontalFirstMoveIsASwipe() {
        XCTAssertEqual(
            DrawerSwipe.axis(locked: .undecided, translationWidth: -20, translationHeight: 4),
            .horizontal
        )
    }

    func testTheLockedAxisNeverChangesMidDrag() {
        XCTAssertEqual(
            DrawerSwipe.axis(locked: .vertical, translationWidth: -200, translationHeight: 1),
            .vertical
        )
        XCTAssertEqual(
            DrawerSwipe.axis(locked: .horizontal, translationWidth: -1, translationHeight: 200),
            .horizontal
        )
    }

    /// Task 790: a closed row leaves a rightward nudge to the tap and
    /// both row states leave vertical and diagonal movement to the scroll.
    func testAClosedRowOnlyTakesLeftwardSwipesButAnOpenRowTakesBoth() {
        for isRevealed in [false, true] {
            XCTAssertFalse(DrawerSwipe.beginsSwipe(isRevealed: isRevealed, translation: .zero))
            for sign: CGFloat in [-1, 1] {
                func begins(_ width: CGFloat, _ height: CGFloat) -> Bool {
                    DrawerSwipe.beginsSwipe(isRevealed: isRevealed, translation: CGSize(width: width, height: height))
                }
                XCTAssertFalse(begins(0, sign * 30))
                XCTAssertFalse(begins(sign * 150, -100))
                XCTAssertEqual(begins(sign * 151, 100), isRevealed || sign < 0)
            }
        }
    }

    /// Task 790: only a completed pan may change which action is exposed.
    func testFlicksSettleInBothDirectionsAndCancellationKeepsTheRestingState() {
        let left = HorizontalPanUpdate(
            startX: 120, translation: CGSize(width: -30, height: 2), velocity: CGSize(width: -100, height: 0)
        )
        let right = HorizontalPanUpdate(
            startX: 120, translation: CGSize(width: 30, height: 2), velocity: CGSize(width: 100, height: 0)
        )
        XCTAssertTrue(DrawerSwipe.revealsDelete(isRevealed: false, end: left))
        XCTAssertFalse(DrawerSwipe.revealsDelete(isRevealed: true, end: right))
        XCTAssertFalse(DrawerSwipe.revealsDelete(isRevealed: false, end: nil))
        XCTAssertTrue(DrawerSwipe.revealsDelete(isRevealed: true, end: nil))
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
