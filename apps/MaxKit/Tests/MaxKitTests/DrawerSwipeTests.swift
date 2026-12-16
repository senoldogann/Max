import XCTest
@testable import MaxKit

/// The drawer's swipes: a row's swipe to delete, and the left-edge
/// pan that opens the drawer itself (task 927).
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

    // MARK: - The edge pan (task 927)

    private func pan(startX: CGFloat, width: CGFloat, height: CGFloat = 2) -> HorizontalPanUpdate {
        HorizontalPanUpdate(startX: startX, translation: CGSize(width: width, height: height), velocity: .zero)
    }

    /// Only a rightward pan starting in the edge strip opens the closed
    /// drawer; only a leftward pan on the strip beside the open drawer
    /// closes it. The reply swipe and swipe-to-delete keep their rows.
    func testOnlyEdgeAndStripPansMoveTheDrawer() {
        func begins(isOpen: Bool, startX: CGFloat, width: CGFloat, height: CGFloat = 2) -> Bool {
            DrawerSwipe.beginsEdgePan(
                isOpen: isOpen, drawerWidth: 330, pan: pan(startX: startX, width: width, height: height))
        }
        XCTAssertTrue(begins(isOpen: false, startX: 4, width: 30))
        XCTAssertTrue(begins(isOpen: false, startX: 20, width: 30))
        XCTAssertFalse(begins(isOpen: false, startX: 21, width: 30))
        XCTAssertFalse(begins(isOpen: false, startX: 120, width: 30))
        XCTAssertFalse(begins(isOpen: false, startX: 4, width: -30))
        XCTAssertFalse(begins(isOpen: false, startX: 4, width: 30, height: 30))
        XCTAssertTrue(begins(isOpen: true, startX: 360, width: -30))
        XCTAssertFalse(begins(isOpen: true, startX: 330, width: -30))
        XCTAssertFalse(begins(isOpen: true, startX: 120, width: -30))
        XCTAssertFalse(begins(isOpen: true, startX: 360, width: 30))
        XCTAssertFalse(DrawerSwipe.beginsEdgePan(isOpen: false, drawerWidth: 0, pan: pan(startX: 4, width: 30)))
    }

    func testTheDrawerFollowsTheFingerWithinItsWidth() {
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: false, drawerWidth: 330, translationWidth: 120), 120)
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: false, drawerWidth: 330, translationWidth: 500), 330)
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: false, drawerWidth: 330, translationWidth: -40), 0)
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: true, drawerWidth: 330, translationWidth: -120), 210)
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: true, drawerWidth: 330, translationWidth: 40), 330)
        XCTAssertEqual(DrawerSwipe.edgePanOffset(isOpen: true, drawerWidth: 330, translationWidth: -500), 0)
    }

    /// Past a third of the width from where it started, or flicked hard
    /// enough that the predicted end is past it, the drawer settles the
    /// way the finger was going; short of that it springs back.
    func testTheDrawerSettlesPastAThirdOrOnAFlick() {
        func settles(isOpen: Bool, offset: CGFloat, velocity: CGFloat = 0) -> Bool {
            DrawerSwipe.settlesOpen(isOpen: isOpen, offset: offset, velocityWidth: velocity, drawerWidth: 330)
        }
        XCTAssertFalse(settles(isOpen: false, offset: 110))
        XCTAssertTrue(settles(isOpen: false, offset: 111))
        XCTAssertTrue(settles(isOpen: true, offset: 221))
        XCTAssertFalse(settles(isOpen: true, offset: 220))
        XCTAssertTrue(settles(isOpen: false, offset: 40, velocity: 300))
        XCTAssertFalse(settles(isOpen: true, offset: 290, velocity: -300))
        XCTAssertFalse(settles(isOpen: false, offset: 200, velocity: -300))
        XCTAssertTrue(settles(isOpen: true, offset: 130, velocity: 300))
        XCTAssertTrue(DrawerSwipe.settlesOpen(isOpen: true, offset: 0, velocityWidth: 0, drawerWidth: 0))
        XCTAssertFalse(DrawerSwipe.settlesOpen(isOpen: false, offset: 0, velocityWidth: 0, drawerWidth: 0))
    }
}
