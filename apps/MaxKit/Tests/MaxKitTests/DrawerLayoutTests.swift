import XCTest
@testable import MaxKit

/// The drawer's share of the screen and the live screen's slide.
final class DrawerLayoutTests: XCTestCase {

    func testDrawerWidthIsTheFixedShareOfTheScreen() {
        XCTAssertEqual(DrawerLayout.drawerWidth(containerWidth: 393), 330.12, accuracy: 0.001)
        XCTAssertEqual(DrawerLayout.drawerWidth(containerWidth: 430), 361.2, accuracy: 0.001)
    }

    func testTheLiveScreenSlidesByExactlyTheDrawerWidth() {
        XCTAssertEqual(
            DrawerLayout.mainScreenOffset(containerWidth: 393),
            DrawerLayout.drawerWidth(containerWidth: 393)
        )
    }

    func testANegativeWidthGivesNoOffset() {
        XCTAssertEqual(DrawerLayout.drawerWidth(containerWidth: -100), 0)
        XCTAssertEqual(DrawerLayout.mainScreenOffset(containerWidth: -100), 0)
    }

    func testTheLiveScreenIsRoundedOnlyWhileTheDrawerIsOpen() {
        XCTAssertEqual(DrawerLayout.mainScreenCornerRadius(isDrawerOpen: true), 24)
        XCTAssertEqual(DrawerLayout.mainScreenCornerRadius(isDrawerOpen: false), 0)
    }

    func testDarkModeDimsTheLiveScreenHarderThanLightMode() {
        XCTAssertEqual(DrawerLayout.scrimOpacity(for: .light), 0.16)
        XCTAssertEqual(DrawerLayout.scrimOpacity(for: .dark), 0.5)
    }
}
