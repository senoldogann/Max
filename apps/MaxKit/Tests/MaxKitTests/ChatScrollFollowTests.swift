import XCTest
@testable import MaxKit

/// Regression tests for the freeze and the keyboard reopen found on the
/// iOS 26.5 Simulator re-check of PR #279 (task 297).
final class ChatScrollFollowTests: XCTestCase {

    /// The freeze, found on the Simulator: send, drag the transcript to
    /// dismiss the keyboard, scroll up a little, and the reply lands 6 s
    /// later. The owner still read at the end while it was out of view, so
    /// every geometry change at rest scrolled to the end; each scroll made
    /// lazy rows take their real heights, which moved the end out of view
    /// again, and the main thread re-ran the transcript forever. However
    /// the rows keep measuring, geometry alone scrolls a few times and stops.
    func testScrollsThatNeverReachTheEndStop() {
        var state = chatScrollStateAtEnd
        var old = keyboardDown(offset: 1_158)
        var scrolls = 0
        for frame in 0..<200 {
            // The reply grows the content; each scroll lands short by an estimate.
            var new = old
            new.contentHeight += frame.isMultiple(of: 2) ? 140 : -60
            new.contentOffsetY = new.contentHeight - new.topInset - new.containerHeight - 120
            let step = chatScrollStep(
                from: old, to: new, state: state, motion: .idle, drag: nil, restingMovesMayBeOwner: false
            )
            scrolls += step.scrollsToEnd ? 1 : 0
            state = step.state
            old = new
        }
        XCTAssertEqual(scrolls, chatScrollSelfScrollLimit)
        XCTAssertTrue(state.atBottom, "the owner still reads at the end; a rest or a tap tries again")
        // The same geometry again writes nothing and scrolls nothing.
        let again = chatScrollStep(from: old, to: old, state: state, motion: .idle, drag: nil, restingMovesMayBeOwner: false)
        XCTAssertEqual(again, ChatScrollStep(state: state, scrollsToEnd: false))
    }

    /// Each time the end comes into view the count starts over, so a reply
    /// growing at the end and the keyboard rising keep following.
    func testTheEndInViewStartsTheCountOver() {
        var state = chatScrollStateAtEnd
        let atEnd = keyboardDown(offset: 1_158)
        var old = atEnd
        for _ in 0..<10 {
            var grown = old
            grown.contentHeight += 200
            let step = chatScrollStep(from: old, to: grown, state: state, motion: .idle, drag: nil, restingMovesMayBeOwner: false)
            XCTAssertTrue(step.scrollsToEnd)
            var landed = grown
            landed.contentOffsetY = grown.contentHeight - grown.topInset - grown.containerHeight
            state = chatScrollStep(from: grown, to: landed, state: step.state, motion: .idle, drag: nil, restingMovesMayBeOwner: false).state
            XCTAssertEqual(state.selfScrolls, 0)
            old = landed
        }
        // A rest starts over too.
        let exhausted = ChatScrollState(atBottom: true, showsJumpToEnd: false, scrollingToEnd: false, selfScrolls: chatScrollSelfScrollLimit)
        XCTAssertEqual(chatScrollPhaseStep(state: exhausted, drag: nil, motion: .idle, metrics: atEnd).state.selfScrolls, 0)
    }

    /// The size-change anchor is read by the layout, so it never flips from
    /// the geometry callback mid-gesture: only at rest, and only when it differs.
    func testTheAnchorChangesOnlyAtRestAndOnlyWhenItDiffers() {
        let up = ChatScrollState(atBottom: false, showsJumpToEnd: false, scrollingToEnd: false, selfScrolls: 0)
        XCTAssertNil(chatScrollAnchorUpdate(.bottom, state: up, motion: .owner))
        XCTAssertNil(chatScrollAnchorUpdate(.bottom, state: up, motion: .animating))
        XCTAssertEqual(chatScrollAnchorUpdate(.bottom, state: up, motion: .idle), .top)
        XCTAssertNil(chatScrollAnchorUpdate(.top, state: up, motion: .idle))
        XCTAssertEqual(chatScrollAnchorUpdate(.top, state: chatScrollStateAtEnd, motion: .idle), .bottom)
        XCTAssertNil(chatScrollAnchorUpdate(.bottom, state: chatScrollStateAtEnd, motion: .idle))
    }

    /// A scroll animating on its own changes nothing, however often it is reported.
    func testAnAnimatingPhaseWritesNothing() {
        let state = ChatScrollState(atBottom: false, showsJumpToEnd: true, scrollingToEnd: true, selfScrolls: 2)
        let step = chatScrollPhaseStep(state: state, drag: nil, motion: .animating, metrics: keyboardDown(offset: 300))
        XCTAssertEqual(step, ChatScrollStep(state: state, scrollsToEnd: false))
    }

    /// FAIL 2 on the Simulator: a slow 250 pt drag dismissed the keyboard,
    /// but the finger's frames landed before the keyboard's inset did, so
    /// one owner frame read 237 pt away with no room made yet and the owner
    /// "left" the end. At rest the end sat 237 pt below the viewport, within
    /// the keyboard's 245 pt plus the slack, and the reopen hid it. Judged
    /// again at rest, the drag keeps the end, and the scroll settles there.
    func testASlowDismissDragIsJudgedAgainAtRest() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        let fingerFirst = keyboardUp(offset: 1_403 - 237)
        let duringDrag = chatScrollStep(
            from: start, to: fingerFirst, state: chatScrollStateAtEnd, motion: .owner, drag: drag, restingMovesMayBeOwner: false
        )
        XCTAssertFalse(duringDrag.state.atBottom)
        let rested = keyboardDown(offset: 1_158 - 237)
        let rest = chatScrollPhaseStep(state: duringDrag.state, drag: drag, motion: .idle, metrics: rested)
        XCTAssertTrue(rest.state.atBottom)
        XCTAssertTrue(rest.scrollsToEnd, "settles at the end once the scroll rests")
        XCTAssertTrue(chatScrollSettlesNow(rest.state, motion: .idle, metrics: rested))
        // The reopen then keeps the end above the keyboard.
        let reopened = keyboardUp(offset: 1_158)
        let reopen = chatScrollStep(
            from: keyboardDown(offset: 1_158), to: reopened, state: rest.state, motion: .idle, drag: nil, restingMovesMayBeOwner: false
        )
        XCTAssertTrue(reopen.scrollsToEnd)
    }

    /// A flick that coasts past the keyboard's height and the slack is a
    /// scroll up, decided once, at rest, the same way every time.
    func testAFlickIsDecidedByWhereItRests() {
        let start = keyboardUp(offset: 1_403)
        let drag = chatScrollDrag(nil, motion: .owner, metrics: start, atBottom: true)
        let within = chatScrollPhaseStep(
            state: chatScrollStateAtEnd, drag: drag, motion: .idle, metrics: keyboardDown(offset: 1_158 - 245 - 32)
        )
        XCTAssertTrue(within.state.atBottom)
        let beyond = chatScrollPhaseStep(
            state: chatScrollStateAtEnd, drag: drag, motion: .idle, metrics: keyboardDown(offset: 1_158 - 450)
        )
        XCTAssertFalse(beyond.state.atBottom)
        XCTAssertFalse(beyond.scrollsToEnd)
        // A drag that began away from the end keeps what its frames decided.
        let away = chatScrollDrag(nil, motion: .owner, metrics: keyboardDown(offset: 400), atBottom: false)
        let up = ChatScrollState(atBottom: false, showsJumpToEnd: false, scrollingToEnd: false, selfScrolls: 0)
        XCTAssertFalse(chatScrollPhaseStep(state: up, drag: away, motion: .idle, metrics: keyboardDown(offset: 1_000)).state.atBottom)
    }

    /// A drag whose first reported geometry already had part of the
    /// keyboard's fall still measures the whole fall from the smallest
    /// viewport it saw.
    func testADragRemembersTheSmallestViewport() {
        let partly = ChatScrollMetrics(contentOffsetY: 1_303, containerHeight: 408, contentHeight: 1_883, topInset: 172, bottomInset: 294)
        var drag = chatScrollDrag(nil, motion: .owner, metrics: partly, atBottom: true)
        drag = chatScrollDragFollowing(drag, to: keyboardUp(offset: 1_403))
        XCTAssertEqual(drag?.smallestViewport, 308)
        // A larger viewport never raises it.
        XCTAssertEqual(chatScrollDragFollowing(drag, to: keyboardDown(offset: 1_158)), drag)
        XCTAssertNil(chatScrollDragFollowing(nil, to: partly))
        let rested = keyboardDown(offset: 1_158 - 240)
        XCTAssertTrue(chatDragKeepsEnd(drag!, to: rested))
        XCTAssertFalse(chatDragKeepsEnd(ChatScrollDrag(start: partly, startedAtEnd: true), to: rested))
    }

    /// A reply that lands under the owner's finger never scrolls the
    /// transcript out from under it; the rest brings it into view. The
    /// owner's own send and an approval still do.
    func testMaxsAdditionsWaitForTheFingerToLift() {
        let old = ChatScrollTail(target: .typingIndicator, lastRow: nil, lastApprovalID: nil, lastOwnerMessageID: nil)
        let reply = ChatScrollTail(target: .runFailure, lastRow: nil, lastApprovalID: nil, lastOwnerMessageID: nil)
        XCTAssertFalse(chatScrollFollowsTail(from: old, to: reply, atBottom: true, ownerScrolling: true))
        XCTAssertTrue(chatScrollFollowsTail(from: old, to: reply, atBottom: true, ownerScrolling: false))
        var approval = reply
        approval.lastApprovalID = "approval"
        XCTAssertTrue(chatScrollFollowsTail(from: old, to: approval, atBottom: false, ownerScrolling: true))
    }

    /// A pending scroll runs a moment later only if the newest geometry
    /// still needs it: never under the finger or mid-glide.
    func testAPendingScrollChecksTheNewestGeometry() {
        var short = keyboardDown(offset: 1_158)
        short.contentHeight += 200
        XCTAssertTrue(chatScrollSettlesNow(chatScrollStateAtEnd, motion: .idle, metrics: short))
        XCTAssertFalse(chatScrollSettlesNow(chatScrollStateAtEnd, motion: .owner, metrics: short))
        XCTAssertFalse(chatScrollSettlesNow(chatScrollStateAtEnd, motion: .idle, metrics: keyboardDown(offset: 1_158)))
        var gliding = chatScrollStateAtEnd
        gliding.scrollingToEnd = true
        XCTAssertFalse(chatScrollSettlesNow(gliding, motion: .idle, metrics: short))
    }

    private func keyboardDown(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 553, contentHeight: 1_883, topInset: 172, bottomInset: 149)
    }

    private func keyboardUp(offset: Double) -> ChatScrollMetrics {
        ChatScrollMetrics(contentOffsetY: offset, containerHeight: 308, contentHeight: 1_883, topInset: 172, bottomInset: 394)
    }
}
