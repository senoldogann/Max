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

    /// Found merging task 579 (watch Max live) with task 595: the full
    /// viewer, opened to watch, would otherwise show only an "Open browser"
    /// button, and the Mac inspector, holding its selection across
    /// segments, would restart a stream on coming back to Live view.
    func testTheViewerStartsAtOnceAndTheInspectorForgetsOnLeaving() {
        var viewer = LivePanelSelection(choice: .desktop, opensOnSelect: true)
        XCTAssertEqual(viewer.presentation(hasChatBrowser: false), .desktop)
        viewer.select(.browser)
        XCTAssertEqual(viewer.presentation(hasChatBrowser: true), .browser)
        viewer.close()
        XCTAssertEqual(viewer.startRequest, .browser)

        var inspector = LivePanelSelection(choice: .browser)
        inspector.open()
        XCTAssertEqual(inspector.presentation(hasChatBrowser: false), .browser)
        inspector.close()
        XCTAssertNil(inspector.startRequest)
        XCTAssertEqual(inspector.choice, .browser)
        XCTAssertEqual(inspector.presentation(hasChatBrowser: false), .preview)
    }
}
