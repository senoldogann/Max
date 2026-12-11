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

    /// The keyboard rising only shrinks the viewport: the offset stays, so
    /// the end slips under the keyboard and the transcript scrolls it back
    /// for an owner who read at the bottom.
    func testKeyboardRisingKeepsAnOwnerAtTheBottomPinned() {
        let before = keyboardDown(offset: 1_883 - 172 - 553)
        let risen = ChatScrollMetrics(contentOffsetY: before.contentOffsetY, containerHeight: 308, contentHeight: 1_883, topInset: 172)
        XCTAssertTrue(chatScrollViewportResized(from: before, to: risen))
        XCTAssertFalse(chatIsAtBottom(risen))
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true))
        // An owner reading further up stays where they read.
        XCTAssertFalse(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: false))
    }

    /// The scroll view may move the offset while the keyboard animates; a
    /// resized viewport is never the owner scrolling away.
    func testAnOffsetMovedWithTheKeyboardIsNotTheOwnerScrolling() {
        let before = keyboardDown(offset: 1_158)
        let risen = keyboardUp(offset: 1_200)
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true))
    }

    /// The keyboard falling clamps the offset to the larger viewport, which
    /// already shows the end: nothing to scroll, and the owner stays pinned.
    func testKeyboardFallingKeepsTheOwnerAtTheBottom() {
        let up = keyboardUp(offset: 1_403)
        let down = keyboardDown(offset: 1_883 - 172 - 553)
        XCTAssertTrue(chatReadsAtBottom(from: up, to: down, wasAtBottom: true))
        XCTAssertFalse(chatScrollKeepsEndInView(from: up, to: down, wasAtBottom: true))
    }

    /// A second line in the composer grows the bar under a still offset.
    func testComposerGrowingKeepsTheEndInView() {
        let before = keyboardUp(offset: 1_403)
        let taller = ChatScrollMetrics(contentOffsetY: 1_403, containerHeight: 250, contentHeight: 1_883, topInset: 172)
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: taller, wasAtBottom: true))
    }

    /// After a chat opens, lazy rows, cards and the live card take their
    /// real heights under a still offset: the end is kept in view. Once the
    /// owner scrolls away, growth leaves them where they read.
    func testRowsMeasuringLateKeepTheEndInViewOnlyAtTheBottom() {
        let opened = keyboardDown(offset: 1_158)
        var measured = opened
        measured.contentHeight += 400
        XCTAssertTrue(chatScrollKeepsEndInView(from: opened, to: measured, wasAtBottom: true))
        let scrolledUp = keyboardDown(offset: 400)
        XCTAssertFalse(chatReadsAtBottom(from: opened, to: scrolledUp, wasAtBottom: true))
        var grownAbove = scrolledUp
        grownAbove.contentHeight += 400
        XCTAssertFalse(chatScrollKeepsEndInView(from: scrolledUp, to: grownAbove, wasAtBottom: false))
    }

    /// The jump circle shows only more than one viewport above the end.
    func testJumpToEndShowsMoreThanAScreenAboveTheEnd() {
        let bottom = 1_883 - 172 - 553.0
        XCTAssertEqual(chatScrollDistanceFromEnd(keyboardDown(offset: bottom)), 0)
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom)))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 300)))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 553)))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardDown(offset: bottom - 554)))
        XCTAssertFalse(
            chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172))
        )
        XCTAssertFalse(chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: 0, containerHeight: 0, contentHeight: 900, topInset: 0)))
    }

    private func keyboardDown(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172)
    }

    private func keyboardUp(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 308, contentHeight: 1_883, topInset: 172)
    }
}
