#if os(macOS)
import Carbon
import XCTest
@testable import MaxKit

final class MacWindowLaunchTests: XCTestCase {
    func testOpeningAsALoginItemLeavesTheMainWindowClosed() {
        XCTAssertFalse(
            MacWindowLaunch.showsMainWindow(
                eventID: kAEOpenApplication, launchOption: keyAELaunchedAsLogInItem
            )
        )
    }

    func testOrdinaryUnknownAndReopenEventsStillShowTheMainWindow() {
        XCTAssertTrue(MacWindowLaunch.showsMainWindow(eventID: kAEOpenApplication, launchOption: nil))
        XCTAssertTrue(MacWindowLaunch.showsMainWindow(eventID: nil, launchOption: nil))
        XCTAssertTrue(
            MacWindowLaunch.showsMainWindow(
                eventID: kAEReopenApplication, launchOption: keyAELaunchedAsLogInItem
            )
        )
    }
}
#endif
