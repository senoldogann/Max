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

    /// The iPhone transcript with the keyboard up, as the Simulator reported
    /// it: an 874 pt screen with 172 pt of top chrome and 394 pt of composer
    /// and keyboard leaves a 308 pt viewport. Scrolled all the way down, the
    /// offset is 1883 - 172 - 308 = 1403.
    func testAtBottomWithTheKeyboardUp() {
        let bottom = keyboardUp(offset: 1_403)
        XCTAssertTrue(chatIsAtBottom(bottom))
        XCTAssertTrue(chatIsAtBottom(keyboardUp(offset: 1_403 - 20)))
        XCTAssertFalse(chatIsAtBottom(keyboardUp(offset: 1_403 - 100)))
    }

    /// The same screen with the keyboard down: the composer and tab bar
    /// take 149 pt, so the viewport is 553 pt.
    func testAtBottomWithTheKeyboardDown() {
        let metrics = { (offset: Double) in
            ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172)
        }
        XCTAssertTrue(chatIsAtBottom(metrics(1_883 - 172 - 553)))
        XCTAssertFalse(chatIsAtBottom(metrics(600)))
    }

    /// A chat shorter than its viewport sits at the bottom: the scroll view
    /// rests at the top, with the offset at minus the top inset.
    func testShortChatIsAtBottom() {
        XCTAssertTrue(
            chatIsAtBottom(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172))
        )
    }

    /// A reply popping in grows the content before the transcript's change
    /// can scroll to it: the owner still reads at the bottom, so Max's
    /// addition is followed.
    func testContentGrowingUnderAStillOffsetKeepsTheOwnerAtTheBottom() {
        let before = keyboardUp(offset: 1_403)
        var grown = before
        grown.contentHeight += 120
        XCTAssertFalse(chatIsAtBottom(grown))
        XCTAssertTrue(chatReadsAtBottom(from: before, to: grown, wasAtBottom: true))
        // An owner who scrolled up stays up while the content grows.
        XCTAssertFalse(chatReadsAtBottom(from: before, to: grown, wasAtBottom: false))
    }

    /// Only a moved offset says where the owner reads now.
    func testScrollingDecidesWhereTheOwnerReads() {
        let bottom = keyboardUp(offset: 1_403)
        XCTAssertFalse(chatReadsAtBottom(from: bottom, to: keyboardUp(offset: 1_200), wasAtBottom: true))
        XCTAssertTrue(chatReadsAtBottom(from: keyboardUp(offset: 1_200), to: bottom, wasAtBottom: false))
    }

    private func keyboardUp(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 308, contentHeight: 1_883, topInset: 172)
    }
}
