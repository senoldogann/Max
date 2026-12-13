import XCTest
@testable import MaxKit

/// Whether a resting move may be the owner's on the platform the tests run on.
private let platformMoves = chatScrollRestingMovesMayBeOwner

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
            ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 0)
        }
        XCTAssertTrue(chatIsAtBottom(metrics(1_883 - 172 - 553)))
        XCTAssertFalse(chatIsAtBottom(metrics(600)))
    }

    /// A chat shorter than its viewport sits at the bottom: the scroll view
    /// rests at the top, with the offset at minus the top inset.
    func testShortChatIsAtBottom() {
        XCTAssertTrue(
            chatIsAtBottom(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172, bottomInset: 0))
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
        XCTAssertTrue(chatReadsAtBottom(from: before, to: grown, wasAtBottom: true, driver: .atRest, drag: nil, restingMovesMayBeOwner: platformMoves))
        // An owner who scrolled up stays up while the content grows.
        XCTAssertFalse(chatReadsAtBottom(from: before, to: grown, wasAtBottom: false, driver: .atRest, drag: nil, restingMovesMayBeOwner: platformMoves))
    }

    /// Only a moved offset says where the owner reads now.
    func testScrollingDecidesWhereTheOwnerReads() {
        let bottom = keyboardUp(offset: 1_403)
        XCTAssertFalse(chatReadsAtBottom(from: bottom, to: keyboardUp(offset: 1_200), wasAtBottom: true, driver: .owner, drag: nil, restingMovesMayBeOwner: platformMoves))
        XCTAssertTrue(chatReadsAtBottom(from: keyboardUp(offset: 1_200), to: bottom, wasAtBottom: false, driver: .owner, drag: nil, restingMovesMayBeOwner: platformMoves))
    }

    /// The keyboard rising only shrinks the viewport: the offset stays, so
    /// the end slips under the keyboard and the transcript scrolls it back
    /// for an owner who read at the bottom.
    func testKeyboardRisingKeepsAnOwnerAtTheBottomPinned() {
        let before = keyboardDown(offset: 1_883 - 172 - 553)
        let risen = ChatScrollMetrics(contentOffsetY: before.contentOffsetY, containerHeight: 308, contentHeight: 1_883, topInset: 172, bottomInset: 0)
        XCTAssertTrue(chatScrollViewportResized(from: before, to: risen))
        XCTAssertFalse(chatIsAtBottom(risen))
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true, driver: .atRest, drag: nil, restingMovesMayBeOwner: platformMoves))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
        // An owner reading further up stays where they read.
        XCTAssertFalse(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: false, driver: .atRest, restingMovesMayBeOwner: platformMoves))
    }

    /// The scroll view may move the offset while the keyboard animates; a
    /// resized viewport is never the owner scrolling away.
    func testAnOffsetMovedWithTheKeyboardIsNotTheOwnerScrolling() {
        let before = keyboardDown(offset: 1_158)
        let risen = keyboardUp(offset: 1_200)
        XCTAssertTrue(chatReadsAtBottom(from: before, to: risen, wasAtBottom: true, driver: .atRest, drag: nil, restingMovesMayBeOwner: platformMoves))
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: risen, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
    }

    /// The keyboard falling clamps the offset to the larger viewport, which
    /// already shows the end: nothing to scroll, and the owner stays pinned.
    func testKeyboardFallingKeepsTheOwnerAtTheBottom() {
        let up = keyboardUp(offset: 1_403)
        let down = keyboardDown(offset: 1_883 - 172 - 553)
        XCTAssertTrue(chatReadsAtBottom(from: up, to: down, wasAtBottom: true, driver: .atRest, drag: nil, restingMovesMayBeOwner: platformMoves))
        XCTAssertFalse(chatScrollKeepsEndInView(from: up, to: down, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
    }

    /// A second line in the composer grows the bar under a still offset.
    func testComposerGrowingKeepsTheEndInView() {
        let before = keyboardUp(offset: 1_403)
        let taller = ChatScrollMetrics(contentOffsetY: 1_403, containerHeight: 250, contentHeight: 1_883, topInset: 172, bottomInset: 0)
        XCTAssertTrue(chatScrollKeepsEndInView(from: before, to: taller, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
    }

    /// After a chat opens, lazy rows, cards and the live card take their
    /// real heights under a still offset: the end is kept in view. Once the
    /// owner scrolls away, growth leaves them where they read.
    func testRowsMeasuringLateKeepTheEndInViewOnlyAtTheBottom() {
        let opened = keyboardDown(offset: 1_158)
        var measured = opened
        measured.contentHeight += 400
        XCTAssertTrue(chatScrollKeepsEndInView(from: opened, to: measured, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
        let scrolledUp = keyboardDown(offset: 400)
        XCTAssertFalse(chatReadsAtBottom(from: opened, to: scrolledUp, wasAtBottom: true, driver: .owner, drag: nil, restingMovesMayBeOwner: platformMoves))
        var grownAbove = scrolledUp
        grownAbove.contentHeight += 400
        XCTAssertFalse(chatScrollKeepsEndInView(from: scrolledUp, to: grownAbove, wasAtBottom: false, driver: .atRest, restingMovesMayBeOwner: platformMoves))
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
            chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172, bottomInset: 0), isShowing: false)
        )
        XCTAssertFalse(chatShowsJumpToEnd(ChatScrollMetrics(contentOffsetY: 0, containerHeight: 0, contentHeight: 900, topInset: 0, bottomInset: 0), isShowing: false))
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
        XCTAssertTrue(chatReadsAtBottom(from: start, to: frame, wasAtBottom: true, driver: .scrollingToEnd, drag: nil, restingMovesMayBeOwner: platformMoves))
        XCTAssertEqual(chatScrollSizeChangeAnchor(atBottom: true), .bottom)
        XCTAssertFalse(chatScrollKeepsEndInView(from: start, to: frame, wasAtBottom: true, driver: .scrollingToEnd, restingMovesMayBeOwner: platformMoves))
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
                    from: bottom, to: shrunk, wasAtBottom: true, driver: .atRest, drag: nil, restingMovesMayBeOwner: movesMayBeOwner
                )
            )
        }
        XCTAssertTrue(chatScrollKeepsEndInView(from: shrunk, to: refilled, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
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
        XCTAssertFalse(chatOwnerScrolled(from: bottom, to: bottom, driver: .owner, restingMovesMayBeOwner: platformMoves))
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
            chatScrollRestsPastEnd(ChatScrollMetrics(contentOffsetY: -172, containerHeight: 553, contentHeight: 553, topInset: 172, bottomInset: 0))
        )
    }

    /// The owner reads at the end with the keyboard up and drags the
    /// transcript down, which dismisses it. The finger may move the offset
    /// before the keyboard's inset lands; then the viewport grows 245 pt and
    /// the scroll view keeps the end at its bottom while the finger pulls
    /// 50 pt further. Judged from where the drag began, the owner still
    /// reads at the end, and the scroll settles there once it rests.
    func testADismissDragAtTheEndKeepsTheEnd() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        XCTAssertEqual(drag, ChatScrollDrag(start: start, startedAtEnd: true))
        var state = chatScrollStateAtEnd
        var old = start
        let frames: [(ChatScrollMetrics, Bool)] = [
            // The finger 60 pt before the inset lands: away, for one frame.
            (keyboardUp(offset: 1_343), false),
            // The inset lands: the end is back in view.
            (keyboardDown(offset: 1_343), true),
            // The end kept at the bottom of the taller viewport, the finger 50 pt further.
            (keyboardDown(offset: 1_158 - 50), true),
        ]
        for (frame, readsAtEnd) in frames {
            let step = chatScrollStep(from: old, to: frame, state: state, motion: .owner, drag: drag, restingMovesMayBeOwner: false)
            XCTAssertEqual(step.state.atBottom, readsAtEnd)
            XCTAssertFalse(step.scrollsToEnd, "never scrolls under the owner's finger")
            state = step.state
            old = frame
        }
        // Without the drag, the last frame read as leaving the end.
        XCTAssertFalse(chatReadsAtBottom(from: keyboardDown(offset: 1_343), to: old, wasAtBottom: true, driver: .owner, drag: nil, restingMovesMayBeOwner: platformMoves))
        // At rest the drag is over, and the end comes back above the composer.
        XCTAssertNil(chatScrollDrag(drag, motion: .idle, metrics: old, atBottom: true))
        XCTAssertTrue(chatScrollSettlesAtEnd(old, atBottom: state.atBottom))
    }

    /// A drag that moves the content further than the keyboard's fall made
    /// room for is a real scroll up, keyboard or not.
    func testARealScrollUpLeavesTheEnd() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        // 245 pt of keyboard and 300 pt more.
        let scrolledUp = keyboardDown(offset: 1_158 - 300)
        XCTAssertTrue(chatDragLeavesEnd(from: start, to: scrolledUp))
        let step = chatScrollStep(from: start, to: scrolledUp, state: chatScrollStateAtEnd, motion: .owner, drag: drag, restingMovesMayBeOwner: false)
        XCTAssertFalse(step.state.atBottom)
        // A hardware keyboard or the Mac: no inset changes, so 100 pt is a scroll.
        let still = keyboardDown(offset: 1_158)
        let hardwareDrag = chatScrollDrag(nil, motion: .owner, metrics: still, atBottom: true)
        let up = keyboardDown(offset: 1_058)
        XCTAssertFalse(
            chatScrollStep(from: still, to: up, state: chatScrollStateAtEnd, motion: .owner, drag: hardwareDrag, restingMovesMayBeOwner: true)
                .state.atBottom
        )
        // Within the slack the owner still reads at the end.
        XCTAssertFalse(chatDragLeavesEnd(from: still, to: keyboardDown(offset: 1_158 - 32)))
        XCTAssertTrue(chatDragLeavesEnd(from: still, to: keyboardDown(offset: 1_158 - 33)))
        // The keyboard's whole height, and no more, is a dismiss drag.
        XCTAssertFalse(chatDragLeavesEnd(from: start, to: keyboardDown(offset: 1_158 - 245 - 32)))
        XCTAssertTrue(chatDragLeavesEnd(from: start, to: keyboardDown(offset: 1_158 - 245 - 33)))
        // A drag that began above the end, or grabbed the jump's glide midway,
        // is judged frame by frame as before.
        XCTAssertEqual(chatScrollDrag(nil, motion: .owner, metrics: keyboardDown(offset: 400), atBottom: true)?.startedAtEnd, false)
        XCTAssertEqual(chatScrollDrag(nil, motion: .owner, metrics: still, atBottom: false)?.startedAtEnd, false)
    }

    /// The drag lasts through every owner phase and ends at rest or when a
    /// scroll animates on its own; its start never moves.
    func testADragKeepsItsStartUntilTheScrollRests() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        XCTAssertEqual(chatScrollDrag(drag, motion: .owner, metrics: keyboardDown(offset: 900), atBottom: false), drag)
        XCTAssertNil(chatScrollDrag(drag, motion: .animating, metrics: start, atBottom: true))
        XCTAssertNil(chatScrollDrag(nil, motion: .idle, metrics: start, atBottom: true))
    }

    /// After a dismiss-drag the owner taps the composer again: the keyboard
    /// rises at rest under a still offset, and the end is brought back above
    /// it, once.
    func testAReopenAfterADismissDragKeepsTheEnd() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        let dismissed = keyboardDown(offset: 1_158)
        let afterDrag = chatScrollStep(from: start, to: dismissed, state: chatScrollStateAtEnd, motion: .owner, drag: drag, restingMovesMayBeOwner: false)
        XCTAssertTrue(afterDrag.state.atBottom)
        let risen = keyboardUp(offset: 1_158)
        let reopen = chatScrollStep(from: dismissed, to: risen, state: afterDrag.state, motion: .idle, drag: nil, restingMovesMayBeOwner: false)
        XCTAssertTrue(reopen.scrollsToEnd)
        XCTAssertTrue(reopen.state.atBottom)
        let landed = chatScrollStep(from: risen, to: start, state: reopen.state, motion: .idle, drag: nil, restingMovesMayBeOwner: false)
        XCTAssertFalse(landed.scrollsToEnd)
        XCTAssertTrue(landed.state.atBottom)
    }

    /// The geometry callback's update converges. Its state holds no length,
    /// so the layout it measures (the rows over a clear frame one viewport
    /// tall: content = max(rows, viewport)) is the same before and after it
    /// writes; the same geometry fed again changes nothing; and a step that
    /// scrolls lands at the end, where the next one stops. Short and long
    /// chats, the keyboard up and down, a sheet shrinking the viewport, and
    /// rows at the largest text size, on iOS and the Mac.
    func testTheGeometryUpdateConverges() {
        let viewports: [(container: Double, bottom: Double)] = [(553, 149), (308, 394), (120, 149), (40, 394)]
        let rowHeights: [Double] = [0, 200, 553, 1_883, 24_000]
        let states = [chatScrollStateAtEnd, ChatScrollState(atBottom: false, showsJumpToEnd: true, scrollingToEnd: false, selfScrolls: 0)]
        for viewport in viewports {
            for rows in rowHeights {
                for state in states {
                    for movesMayBeOwner in [false, true] {
                        let content = max(rows, viewport.container)
                        var metrics = ChatScrollMetrics(
                            contentOffsetY: 300, containerHeight: viewport.container, contentHeight: content,
                            topInset: 172, bottomInset: viewport.bottom
                        )
                        metrics.contentOffsetY = min(metrics.contentOffsetY, endOffset(metrics))
                        var step = chatScrollStep(
                            from: metrics, to: metrics, state: state, motion: .idle, drag: nil, restingMovesMayBeOwner: movesMayBeOwner
                        )
                        var previous = metrics
                        if step.scrollsToEnd {
                            var landed = metrics
                            landed.contentOffsetY = endOffset(metrics)
                            step = chatScrollStep(
                                from: metrics, to: landed, state: step.state, motion: .idle, drag: nil, restingMovesMayBeOwner: movesMayBeOwner
                            )
                            XCTAssertFalse(step.scrollsToEnd)
                            previous = landed
                        }
                        // The layout reads none of the state: the content keeps its height.
                        XCTAssertEqual(max(rows, viewport.container), previous.contentHeight)
                        let again = chatScrollStep(
                            from: previous, to: previous, state: step.state, motion: .idle, drag: nil, restingMovesMayBeOwner: movesMayBeOwner
                        )
                        XCTAssertEqual(again.state, step.state)
                        XCTAssertFalse(again.scrollsToEnd)
                    }
                }
            }
        }
    }

    /// The owner's drag, fling or a system scroll never makes the transcript
    /// scroll itself mid-gesture; the end is checked once it rests.
    func testTheEndIsNeverKeptUnderTheOwnersFinger() {
        let up = keyboardUp(offset: 1_403)
        var grown = up
        grown.contentHeight += 200
        XCTAssertFalse(chatScrollKeepsEndInView(from: up, to: grown, wasAtBottom: true, driver: .owner, restingMovesMayBeOwner: platformMoves))
        XCTAssertTrue(chatScrollKeepsEndInView(from: up, to: grown, wasAtBottom: true, driver: .atRest, restingMovesMayBeOwner: platformMoves))
        XCTAssertTrue(chatScrollSettlesAtEnd(grown, atBottom: true))
    }

    /// Where a scroll to the end puts the offset: the content's end at the
    /// viewport's bottom, or the top for a chat shorter than its viewport.
    private func endOffset(_ metrics: ChatScrollMetrics) -> Double {
        max(-metrics.topInset, metrics.contentHeight - metrics.topInset - metrics.containerHeight)
    }

    private func keyboardDown(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 149)
    }

    private func keyboardUp(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 308, contentHeight: 1_883, topInset: 172, bottomInset: 394)
    }
}
