import XCTest
@testable import MaxKit

final class LivePanelSelectionTests: XCTestCase {
    /// Task 595: the inspector used to mount a browser stream on appear.
    func testAppearingAndPickingSendNoStartRequest() {
        var selection = LivePanelSelection(choice: .browser)
        XCTAssertNil(selection.startRequest)
        XCTAssertEqual(selection.presentation(hasChatBrowser: false), .preview)

        selection.select(.desktop)
        XCTAssertNil(selection.startRequest)
        XCTAssertEqual(selection.presentation(hasChatBrowser: true), .preview)

        selection.open()
        XCTAssertEqual(selection.startRequest, .desktop)
        XCTAssertEqual(selection.presentation(hasChatBrowser: true), .desktop)
        selection.select(.browser)
        XCTAssertNil(selection.startRequest)
        XCTAssertEqual(selection.presentation(hasChatBrowser: false), .preview)
    }

    /// The chat can display a frame without issuing an inspector watch.
    func testActiveChatBrowserIsBorrowedWithoutStartingAnotherStream() {
        var selection = LivePanelSelection(choice: .browser)
        XCTAssertNil(selection.startRequest)
        XCTAssertEqual(selection.presentation(hasChatBrowser: true), .chatBrowser)
        XCTAssertEqual(selection.presentation(hasChatBrowser: false), .preview)

        selection.open()
        XCTAssertEqual(selection.startRequest, .browser)
        XCTAssertEqual(selection.presentation(hasChatBrowser: true), .browser)
    }
}
