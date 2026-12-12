import XCTest
@testable import MaxKit

/// What an open drawer keeps out of VoiceOver's reach (task 301).
final class DrawerCoverageTests: XCTestCase {

    func testAnOpenDrawerCoversTheTopChromeAndTheComposer() {
        XCTAssertEqual(
            Set(DrawerCoveredControl.allCases.map(\.rawValue)),
            Set(["topChrome", "composer"])
        )
        for control in DrawerCoveredControl.allCases {
            XCTAssertTrue(control.isCovered(drawerOpen: true), "\(control) stayed reachable")
        }
    }

    func testAClosedDrawerCoversNothing() {
        for control in DrawerCoveredControl.allCases {
            XCTAssertFalse(control.isCovered(drawerOpen: false), "\(control) hid with no drawer")
        }
    }

    func testTheComposerKeepsTheKeyboardOnlyWhileTheDrawerIsClosed() {
        XCTAssertTrue(DrawerCoveredControl.keepsComposerFocus(drawerOpen: false))
        XCTAssertFalse(DrawerCoveredControl.keepsComposerFocus(drawerOpen: true))
    }

    /// Found in the Simulator pass of PR #305: with the drawer open, the composer's text view, the
    /// menu circle and the tab bar were listed in the accessibility snapshot; the open drawer's
    /// layer now carries the modal trait so VoiceOver stays inside it.
    func testTheDrawerLayerIsModalOnlyWhileTheDrawerIsOpen() {
        XCTAssertEqual(DrawerLayout.drawerLayerTraits(isDrawerOpen: true), .isModal)
        XCTAssertEqual(DrawerLayout.drawerLayerTraits(isDrawerOpen: false), [])
    }

    /// The scrim's close element covers the strip beside the drawer, never the whole screen.
    func testTheCloseTargetCoversOnlyTheStripBesideTheDrawer() {
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: 400), 64, accuracy: 0.01)
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: 0), 0)
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: -50), 0)
    }
}
