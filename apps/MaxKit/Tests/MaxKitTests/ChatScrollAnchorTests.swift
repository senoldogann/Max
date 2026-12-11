import XCTest
@testable import MaxKit

final class ChatScrollAnchorTests: XCTestCase {

    /// At the bottom a size change keeps the bottom; scrolled up it keeps
    /// the topmost visible row, so an appearance change (or a resize)
    /// never moves the message the owner is reading.
    func testSizeChangeAnchorFollowsWhereTheOwnerReads() {
        XCTAssertEqual(chatScrollSizeChangeAnchor(atBottom: true), .bottom)
        XCTAssertEqual(chatScrollSizeChangeAnchor(atBottom: false), .top)
    }

    func testAtBottomWithinSlackOfTheContentEnd() {
        XCTAssertTrue(chatIsAtBottom(visibleBottom: 1_000, contentHeight: 1_000))
        XCTAssertTrue(chatIsAtBottom(visibleBottom: 980, contentHeight: 1_000))
        XCTAssertFalse(chatIsAtBottom(visibleBottom: 900, contentHeight: 1_000))
    }

    /// A chat shorter than its viewport sits at the bottom.
    func testShortChatIsAtBottom() {
        XCTAssertTrue(chatIsAtBottom(visibleBottom: 800, contentHeight: 300))
    }
}
