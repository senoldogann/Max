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
}
