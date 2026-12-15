import XCTest
@testable import MaxKit

/// What an open drawer keeps out of VoiceOver's reach (task 301).
final class DrawerCoverageTests: XCTestCase {

    /// The jump-to-end circle joins the covered controls: PR #305's review
    /// (finding 7, task 483) found it covered by the open drawer but not
    /// hidden on its own, so a circle that was just used could stay
    /// reachable under the hidden live screen. The live mini player's leaf
    /// buttons follow for the same reason (task 656, from the review of
    /// patch 1305): each has its own case, while the avatar identity and
    /// the composer's trailing buttons reuse their parents' cases
    /// (`topChrome` and `composer`) at the leaf. The mini player's root
    /// element (with its caption) and the name pill's text get cases too
    /// (task 656 follow-up): one rule for all of it, every control the
    /// drawer covers leaves the accessibility tree.
    func testAnOpenDrawerCoversEveryFloatingControlLeafByLeaf() {
        XCTAssertEqual(
            Set(DrawerCoveredControl.allCases.map(\.rawValue)),
            Set([
                "topChrome", "namePillText", "composer", "jumpToEnd",
                "liveMiniPlayer", "liveMiniFold", "liveMiniMaximize", "liveMiniPill",
            ])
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

    /// The open drawer's layer carries the modal trait as a container-level guard beside the live
    /// screen's own hidden flag; only that layer's children are reachable while the drawer is open.
    func testTheDrawerLayerIsModalOnlyWhileTheDrawerIsOpen() {
        XCTAssertEqual(DrawerLayout.drawerLayerTraits(isDrawerOpen: true), .isModal)
        XCTAssertEqual(DrawerLayout.drawerLayerTraits(isDrawerOpen: false), [])
    }

    /// The closed drawer's layer still spans the screen; left in the accessibility tree it covered
    /// every control of the live screen for a hit test.
    func testTheDrawerLayerLeavesTheAccessibilityTreeWhileTheDrawerIsClosed() {
        XCTAssertTrue(DrawerLayout.drawerLayerIsHidden(isDrawerOpen: false))
        XCTAssertFalse(DrawerLayout.drawerLayerIsHidden(isDrawerOpen: true))
    }

    /// The scrim's close element covers the strip beside the drawer, never the whole screen.
    func testTheCloseTargetCoversOnlyTheStripBesideTheDrawer() {
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: 400), 64, accuracy: 0.01)
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: 0), 0)
        XCTAssertEqual(DrawerLayout.visibleStripWidth(containerWidth: -50), 0)
    }
}
