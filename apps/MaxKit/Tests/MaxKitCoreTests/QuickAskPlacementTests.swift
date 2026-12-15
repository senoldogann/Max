import Foundation
import XCTest

@testable import MaxKitCore

/// Where the quick-ask panel opens: the screen holding the mouse, the middle
/// of its visible area, and the inset that keeps the whole panel on screen.
final class QuickAskPlacementTests: XCTestCase {
    /// The built-in display, with the menu bar taken off the top.
    private let builtIn = QuickAskScreen(
        frame: QuickAskRect(x: 0, y: 0, width: 1920, height: 1080),
        visibleFrame: QuickAskRect(x: 0, y: 0, width: 1920, height: 1055)
    )
    /// A second display to the right, flush with the first.
    private let external = QuickAskScreen(
        frame: QuickAskRect(x: 1920, y: 0, width: 1512, height: 982),
        visibleFrame: QuickAskRect(x: 1920, y: 0, width: 1512, height: 982)
    )
    private let panel = QuickAskSize(width: 560, height: 168)

    func testThePanelSitsInTheMiddleOfTheScreenTheMouseIsOn() {
        let frame = quickAskPanelFrame(
            screens: [builtIn, external], mouse: QuickAskPoint(x: 2600, y: 500), panelSize: panel
        )
        XCTAssertEqual(
            frame,
            QuickAskRect(x: 1920 + (1512 - 560) / 2, y: (982 - 168) / 2, width: 560, height: 168)
        )
    }

    func testMouseOnNoScreenFallsBackToTheFirstOne() {
        let frame = quickAskPanelFrame(
            screens: [builtIn, external], mouse: QuickAskPoint(x: -50, y: -50), panelSize: panel
        )
        XCTAssertEqual(frame?.x, (1920 - 560) / 2)
        XCTAssertEqual(frame?.y, (1055 - 168) / 2)
    }

    /// The Dock takes room from the visible area, and the panel follows the
    /// visible area rather than the whole display.
    func testTheVisibleFrameWinsOverTheWholeScreen() {
        let docked = QuickAskScreen(
            frame: QuickAskRect(x: 0, y: 0, width: 1920, height: 1080),
            visibleFrame: QuickAskRect(x: 0, y: 80, width: 1920, height: 975)
        )
        let frame = quickAskPanelFrame(
            screens: [docked], mouse: QuickAskPoint(x: 100, y: 100), panelSize: panel
        )
        XCTAssertEqual(frame?.y, 80 + (975 - 168) / 2)
    }

    func testThePanelKeepsItsInsetOnEveryEdge() throws {
        let frame = try XCTUnwrap(
            quickAskPanelFrame(
                screens: [builtIn], mouse: QuickAskPoint(x: 10, y: 10), panelSize: panel
            )
        )
        XCTAssertGreaterThanOrEqual(frame.minX, 24)
        XCTAssertLessThanOrEqual(frame.maxX, 1920 - 24)
        XCTAssertGreaterThanOrEqual(frame.minY, 24)
        XCTAssertLessThanOrEqual(frame.maxY, 1055 - 24)
    }

    /// A screen too small for the panel keeps the panel's top-left corner
    /// inside the inset; the rest overflows, which is all that can be done.
    func testAScreenTooSmallForThePanelAnchorsItAtTheTopLeft() {
        let small = QuickAskScreen(
            frame: QuickAskRect(x: 0, y: 0, width: 400, height: 300),
            visibleFrame: QuickAskRect(x: 0, y: 0, width: 400, height: 300)
        )
        let frame = quickAskPanelFrame(
            screens: [small], mouse: QuickAskPoint(x: 10, y: 10), panelSize: panel
        )
        XCTAssertEqual(frame, QuickAskRect(x: 24, y: (300 - 168) / 2, width: 560, height: 168))
    }

    /// Two screens that touch share an edge, and the screen the edge starts
    /// belongs to is the one the mouse is on.
    func testATouchingEdgeBelongsToTheScreenItStarts() {
        let frame = quickAskPanelFrame(
            screens: [builtIn, external], mouse: QuickAskPoint(x: 1920, y: 10), panelSize: panel
        )
        XCTAssertEqual(frame?.x, 1920 + (1512 - 560) / 2)
    }

    func testTheFarEdgeOfAScreenIsNotOnIt() {
        let builtInFrame = builtIn.frame
        XCTAssertTrue(builtInFrame.contains(QuickAskPoint(x: 0, y: 0)))
        XCTAssertFalse(builtInFrame.contains(QuickAskPoint(x: 1920, y: 500)))
        XCTAssertFalse(builtInFrame.contains(QuickAskPoint(x: 500, y: 1080)))
    }

    func testNoScreensMeansNoFrame() {
        XCTAssertNil(
            quickAskPanelFrame(screens: [], mouse: QuickAskPoint(x: 0, y: 0), panelSize: panel)
        )
    }

    func testTheDefaultPanelSizeIsThePanelTheContentDraws() {
        XCTAssertEqual(QuickAskPlacement.panelSize, QuickAskSize(width: 560, height: 168))
        XCTAssertEqual(QuickAskPlacement.inset, 24)
    }
}
