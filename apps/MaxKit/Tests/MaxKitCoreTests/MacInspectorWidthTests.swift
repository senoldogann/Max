import XCTest

@testable import MaxKitCore

/// The Mac inspector's drag width (task 797): 420 pt at rest, 280 pt at
/// the narrowest, at most 45% of the window while it pushes the chat
/// column, and wider only as an overlay that keeps the rail in sight.
final class MacInspectorWidthTests: XCTestCase {

    private let railWidth: Double = 84

    func testTheDefaultWidthShowsUnchangedOnAWideWindow() {
        XCTAssertEqual(
            clampedInspectorWidth(
                MacInspectorWidth.defaultWidth, windowWidth: 1440,
                railWidth: railWidth, overlays: false
            ),
            420
        )
    }

    func testDraggingNarrowerStopsAtTheMinimum() {
        XCTAssertEqual(
            clampedInspectorWidth(
                120, windowWidth: 1440, railWidth: railWidth, overlays: false
            ),
            MacInspectorWidth.minimumWidth
        )
    }

    func testDraggingWiderStopsAtFortyFivePercentOfTheWindow() {
        XCTAssertEqual(
            clampedInspectorWidth(
                900, windowWidth: 1200, railWidth: railWidth, overlays: false
            ),
            540
        )
    }

    func testTheChatColumnKeepsItsMinimumOnAJustWideEnoughWindow() {
        // 45% of 900 would leave the chat under its 420 pt floor.
        XCTAssertEqual(
            clampedInspectorWidth(
                600, windowWidth: 900, railWidth: railWidth, overlays: false
            ),
            900 - railWidth - 420
        )
    }

    func testAnOverlayMayWidenPastThePushingShare() {
        XCTAssertEqual(
            clampedInspectorWidth(
                700, windowWidth: 850, railWidth: railWidth, overlays: true
            ),
            850 - railWidth - 120
        )
        XCTAssertEqual(
            clampedInspectorWidth(
                MacInspectorWidth.defaultWidth, windowWidth: 850,
                railWidth: railWidth, overlays: true
            ),
            420
        )
    }

    func testTheDefaultWidthFitsAtTheOverlayBreakpoint() {
        // Crossing into pushing must not shrink the resting panel.
        XCTAssertEqual(
            clampedInspectorWidth(
                MacInspectorWidth.defaultWidth,
                windowWidth: MacInspectorWidth.overlayBreakpoint,
                railWidth: railWidth + 1, overlays: false
            ),
            MacInspectorWidth.defaultWidth
        )
    }

    func testAVeryNarrowWindowStillShowsTheMinimumPanel() {
        XCTAssertEqual(
            clampedInspectorWidth(
                MacInspectorWidth.defaultWidth, windowWidth: 480,
                railWidth: railWidth, overlays: true
            ),
            MacInspectorWidth.minimumWidth
        )
    }
}
