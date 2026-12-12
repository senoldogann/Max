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
        XCTAssertTrue(chatReadsAtBottom(from: before, to: grown, wasAtBottom: true, driver: .atRest))
        // An owner who scrolled up stays up while the content grows.
        XCTAssertFalse(chatReadsAtBottom(from: before, to: grown, wasAtBottom: false, driver: .atRest))
    }

    /// Only a moved offset says where the owner reads now.
    func testScrollingDecidesWhereTheOwnerReads() {
        let bottom = keyboardUp(offset: 1_403)
        XCTAssertFalse(chatReadsAtBottom(from: bottom, to: keyboardUp(offset: 1_200), wasAtBottom: true, driver: .owner))
        XCTAssertTrue(chatReadsAtBottom(from: keyboardUp(offset: 1_200), to: bottom, wasAtBottom: false, driver: .owner))
    }

    /// The keyboard rising only shrinks the viewport: the offset stays, so
    /// the end slips under the keyboard and the transcript scrolls it back
    /// for an owner who read at the bottom.
    func testKeyboardRisingKeepsAnOwnerAtTheBottomPinned() {
        let before = keyboardDown(offset: 1_883 - 172 - 553)
        let risen = ChatScrollMetrics(contentOffsetY: before.contentOffsetY, containerHeight: 308, contentHeight: 1_883, topInset: 172)
        XCTAssertTrue(chatScrollViewportResized(from: before, to: risen))
        XCTAssertFalse(chatIsAtBottom(risen))
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true, driver: .atRest))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true, driver: .atRest))
        // An owner reading further up stays where they read.
        XCTAssertFalse(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: false, driver: .atRest))
    }

    /// The scroll view may move the offset while the keyboard animates; a
    /// resized viewport is never the owner scrolling away.
    func testAnOffsetMovedWithTheKeyboardIsNotTheOwnerScrolling() {
        let before = keyboardDown(offset: 1_158)
        let risen = keyboardUp(offset: 1_200)
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true, driver: .atRest))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true, driver: .atRest))
    }

    /// The keyboard falling clamps the offset to the larger viewport, which
    /// already shows the end: nothing to scroll, and the owner stays pinned.
    func testKeyboardFallingKeepsTheOwnerAtTheBottom() {
        let up = keyboardUp(offset: 1_403)
        let down = keyboardDown(offset: 1_883 - 172 - 553)
        XCTAssertTrue(chatReadsAtBottom(from: up, to: down, wasAtBottom: true, driver: .atRest))
        XCTAssertFalse(chatScrollKeepsEndInView(from: up, to: down, wasAtBottom: true, driver: .atRest))
    }

    /// A second line in the composer grows the bar under a still offset.
    func testComposerGrowingKeepsTheEndInView() {
        let before = keyboardUp(offset: 1_403)
        let taller = ChatScrollMetrics(contentOffsetY: 1_403, containerHeight: 250, contentHeight: 1_883, topInset: 172)
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: taller, wasAtBottom: true, driver: .atRest))
    }

    /// After a chat opens, lazy rows, cards and the live card take their
    /// real heights under a still offset: the end is kept in view. Once the
    /// owner scrolls away, growth leaves them where they read.
    func testRowsMeasuringLateKeepTheEndInViewOnlyAtTheBottom() {
        let opened = keyboardDown(offset: 1_158)
        var measured = opened
        measured.contentHeight += 400
        XCTAssertTrue(chatScrollKeepsEndInView(from: opened, to: measured, wasAtBottom: true, driver: .atRest))
        let scrolledUp = keyboardDown(offset: 400)
        XCTAssertFalse(chatReadsAtBottom(from: opened, to: scrolledUp, wasAtBottom: true, driver: .owner))
        var grownAbove = scrolledUp
        grownAbove.contentHeight += 400
        XCTAssertFalse(chatScrollKeepsEndInView(from: scrolledUp, to: grownAbove, wasAtBottom: false, driver: .atRest))
    }

    /// The jump circle shows only more than one screen above the end: the
    /// scroll view's whole 874 pt height, the same with the keyboard up or
    /// down, never the viewport the keyboard shrinks.
    func testJumpToEndShowsMoreThanAScreenAboveTheEnd() {
        let bottom = 1_883 - 172 - 553.0
        XCTAssertEqual(keyboardDown(offset: bottom).screenHeight, 874)
        XCTAssertEqual(keyboardUp(offset: 1_403).screenHeight, 874)
        XCTAssertEqual(chatScrollDistanceFromEnd(keyboardDown(offset: bottom)), 0)
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom), isShowing: false))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 553), isShowing: false))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 874), isShowing: false))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardDown(offset: bottom - 875), isShowing: false))
        XCTAssertFalse(
            chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172), isShowing: false)
        )
        XCTAssertFalse(chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: 0, containerHeight: 0, contentHeight: 900, topInset: 0), isShowing: false))
    }

    /// A shown circle stays until the end is back within three quarters of
    /// a screen (655.5 pt of 874), so rows measuring at the one-screen edge
    /// cannot flip it every frame; that flipping froze the app.
    func testAShownJumpCircleStaysUntilTheEndIsWellBackInView() {
        let bottom = 1_883 - 172 - 553.0
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 874), isShowing: false))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardDown(offset: bottom - 874), isShowing: true))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardDown(offset: bottom - 656), isShowing: true))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 655), isShowing: true))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: bottom - 700), isShowing: false))
    }

    /// The Simulator showed the circle 360 pt above the end with the
    /// keyboard up, where the viewport is only 308 pt: less than a screen.
    func testJumpToEndIgnoresTheKeyboardShrinkingTheViewport() {
        XCTAssertFalse(chatShowsJumpToEnd(keyboardUp(offset: 1_403 - 360), isShowing: false))
        XCTAssertFalse(chatShowsJumpToEnd(keyboardDown(offset: 1_158 - 360), isShowing: false))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardUp(offset: 1_403 - 900), isShowing: false))
        XCTAssertTrue(chatShowsJumpToEnd(keyboardDown(offset: 1_158 - 900), isShowing: false))
    }

    /// The owner's touch always wins; otherwise the transcript's own glide
    /// to the end, then any other animation as the owner's, then layout.
    func testScrollPhaseDecidesWhoMovesTheOffset() {
        XCTAssertEqual(chatScrollDriver(.owner, scrollingToEnd: true), .owner)
        XCTAssertEqual(chatScrollDriver(.owner, scrollingToEnd: false), .owner)
        XCTAssertEqual(chatScrollDriver(.animating, scrollingToEnd: true), .scrollingToEnd)
        XCTAssertEqual(chatScrollDriver(.idle, scrollingToEnd: true), .scrollingToEnd)
        // A scroll the transcript did not start, such as a tap on the status bar.
        XCTAssertEqual(chatScrollDriver(.animating, scrollingToEnd: false), .owner)
        XCTAssertEqual(chatScrollDriver(.idle, scrollingToEnd: false), .atRest)
    }

    /// Tapping the circle: the glide's first frames are still far from the
    /// end, yet the owner reads at the bottom from the tap on, so the size
    /// change anchor is the bottom and nothing scrolls a second time mid-glide.
    func testJumpGlideIsNotTheOwnerScrollingAway() {
        let start = keyboardDown(offset: 200)
        let frame = keyboardDown(offset: 260)
        XCTAssertTrue(chatReadsAtBottom(from: start, to: frame, wasAtBottom: true, driver: .scrollingToEnd))
        XCTAssertEqual(chatScrollSizeChangeAnchor(atBottom: true), .bottom)
        XCTAssertFalse(chatScrollKeepsEndInView(from: start, to: frame, wasAtBottom: true, driver: .scrollingToEnd))
        // Rows measured on the way left the glide short: it finishes at rest.
        var short = keyboardDown(offset: 1_158)
        short.contentHeight += 120
        XCTAssertTrue(chatScrollSettlesAtEnd(short, atBottom: true))
        XCTAssertFalse(chatScrollSettlesAtEnd(keyboardDown(offset: 1_158), atBottom: true))
        // The owner's own fling that stops short of the end stays where it stopped.
        XCTAssertFalse(chatScrollSettlesAtEnd(keyboardDown(offset: 900), atBottom: false))
    }

    /// A reconnect reloads the chat: the content shrinks and grows again
    /// under a resting offset, which the scroll view clamps. That is layout,
    /// not the owner, so the end is brought back above the composer.
    func testContentReloadUnderARestingOffsetKeepsTheOwnerAtTheBottom() {
        let bottom = keyboardDown(offset: 1_158)
        let shrunk = ChatScrollMetrics(contentOffsetY: 600, containerHeight: 553, contentHeight: 1_325, topInset: 172, bottomInset: 149)
        let refilled = ChatScrollMetrics(contentOffsetY: 600, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 149)
        for movesMayBeOwner in [true, false] {
            XCTAssertFalse(chatOwnerScrolled(from: bottom, to: shrunk, driver: .atRest, restingMovesMayBeOwner: movesMayBeOwner))
            XCTAssertTrue(
                chatReadsAtBottom(
                    from: bottom, to: shrunk, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: movesMayBeOwner
                )
            )
        }
        XCTAssertTrue(chatScrollKeepsEndInView(from: shrunk, to: refilled, wasAtBottom: true, driver: .atRest))
    }

    /// On iOS a resting scroll view moves only with layout; on the Mac a
    /// wheel may scroll without a phase, so a plain resting move is the owner's.
    func testRestingMovesAreTheOwnerOnlyWhereAWheelHasNoPhase() {
        let bottom = keyboardDown(offset: 1_158)
        let up = keyboardDown(offset: 700)
        XCTAssertFalse(chatOwnerScrolled(from: bottom, to: up, driver: .atRest, restingMovesMayBeOwner: false))
        XCTAssertTrue(chatOwnerScrolled(from: bottom, to: up, driver: .atRest, restingMovesMayBeOwner: true))
        XCTAssertFalse(chatOwnerScrolled(from: bottom, to: up, driver: .scrollingToEnd, restingMovesMayBeOwner: true))
        XCTAssertTrue(chatOwnerScrolled(from: bottom, to: up, driver: .owner, restingMovesMayBeOwner: false))
        XCTAssertFalse(chatOwnerScrolled(from: bottom, to: bottom, driver: .owner))
    }

    /// An offset left past the content's end shows an empty transcript; a
    /// scroll at rest there lands at the end again.
    func testAnOffsetRestingPastTheEndIsBroughtBack() {
        let blank = ChatScrollMetrics(contentOffsetY: 5_000, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 149)
        XCTAssertTrue(chatScrollRestsPastEnd(blank))
        XCTAssertTrue(chatScrollSettlesAtEnd(blank, atBottom: false))
        XCTAssertFalse(chatScrollRestsPastEnd(keyboardDown(offset: 1_158)))
        XCTAssertFalse(chatScrollRestsPastEnd(keyboardDown(offset: 1_158 + 20)))
        // A short chat resting at the top never counts.
        XCTAssertFalse(
            chatScrollRestsPastEnd(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172))
        )
    }

    private func keyboardDown(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 149)
    }

    private func keyboardUp(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 308, contentHeight: 1_883, topInset: 172, bottomInset: 394)
    }
}
