import XCTest
@testable import MaxKitCore

/// A reply bubble lands softly with a small pop (task 907, owner
/// problem report 12297d28 part 2): only a reply that completes live
/// animates, from about 0.92 scale with a fade under 300 ms; history,
/// scrolling back, re-renders, streaming and Reduce Motion never do.
final class BubbleArrivalTests: XCTestCase {

    func testLiveArrivalAnimates() {
        XCTAssertTrue(
            BubbleArrival.shouldAnimate(
                isLiveArrival: true, reduceMotion: false, alreadyArrived: false))
    }

    /// History loaded on open and a bubble scrolled back into view are
    /// not live arrivals; neither is a reply still streaming, which
    /// stays hidden until its run ends and only then completes live.
    func testHistoryAndStreamingDoNotAnimate() {
        XCTAssertFalse(
            BubbleArrival.shouldAnimate(
                isLiveArrival: false, reduceMotion: false, alreadyArrived: false))
    }

    func testReduceMotionShowsTheBubbleAtRest() {
        XCTAssertFalse(
            BubbleArrival.shouldAnimate(
                isLiveArrival: true, reduceMotion: true, alreadyArrived: false))
    }

    /// Once landed, a re-render never re-runs the pop.
    func testAlreadyArrivedDoesNotAnimateAgain() {
        XCTAssertFalse(
            BubbleArrival.shouldAnimate(
                isLiveArrival: true, reduceMotion: false, alreadyArrived: true))
    }

    /// The pop stays soft and short: a slight scale-down, a partial
    /// fade, a light bounce, and a spring under the 300 ms budget.
    /// The screen's mark delay waits out the spring so marking the
    /// reply shown cannot cut the landing short.
    func testPopIsSoftAndUnder300Milliseconds() {
        XCTAssertTrue((0.9...0.95).contains(BubbleArrival.startingScale))
        XCTAssertTrue((0.2...0.6).contains(BubbleArrival.startingOpacity))
        XCTAssertTrue((0.15..<0.3).contains(BubbleArrival.durationSeconds))
        XCTAssertTrue((0.05...0.3).contains(BubbleArrival.bounce))
        XCTAssertTrue((300...450).contains(BubbleArrival.markDelayMilliseconds))
        // A completion the owner does not see within the window is
        // history, so scrolling to it later never pops.
        XCTAssertTrue((1000...3000).contains(BubbleArrival.appearanceWindowMilliseconds))
    }

    // MARK: - Rows already mounted (task 922, dot's review of #1079)

    /// The order that lost the pop: eligibility mirrored in `onChange`
    /// after insertion mounted the row as history, then flipped it
    /// eligible — no pop, multipart text retracted. Derived in the
    /// inserting render, a live row is live from its first frame.
    func testRowMountedLiveRevealsProgressivelyFromTheFirstFrame() {
        let phase = BubbleArrival.phaseAtMount(isLiveArrival: true)
        XCTAssertEqual(phase, .live)
        XCTAssertTrue(BubbleArrival.showsPartsProgressively(
            phase: phase, isLiveArrival: true, reduceMotion: false))
        XCTAssertFalse(BubbleArrival.reportsArrivalDone(phase: phase, isLiveArrival: true))
        XCTAssertTrue(BubbleArrival.shouldAnimate(
            isLiveArrival: phase == .live, reduceMotion: false, alreadyArrived: false))
    }

    /// An interrupted reply already visible reuses its id when it
    /// completes live: mounted as history, it neither pops nor
    /// retracts, and reports done at once to be marked shown.
    func testInterruptedRowMountedAsHistoryNeverRetracts() {
        let phase = BubbleArrival.phaseAtMount(isLiveArrival: false)
        XCTAssertEqual(phase, .history)
        XCTAssertFalse(BubbleArrival.showsPartsProgressively(
            phase: phase, isLiveArrival: true, reduceMotion: false))
        XCTAssertFalse(BubbleArrival.shouldAnimate(
            isLiveArrival: phase == .live, reduceMotion: false, alreadyArrived: false))
        XCTAssertTrue(BubbleArrival.reportsArrivalDone(phase: phase, isLiveArrival: true))
        XCTAssertFalse(BubbleArrival.reportsArrivalDone(phase: phase, isLiveArrival: false))
    }

    /// A row mounted live but retired unseen by the appearance window
    /// (or marked shown when it left) is history on return: no pop,
    /// no replayed reveal. Fast scrolling and reopening mount history
    /// rows whole and at rest; Reduce Motion shows a live row whole.
    func testRetiredHistoryAndReduceMotionRowsShowEveryPartAtOnce() {
        let live = BubbleArrival.phaseAtMount(isLiveArrival: true)
        XCTAssertFalse(BubbleArrival.isLive(phase: live, isLiveArrival: false))
        XCTAssertFalse(BubbleArrival.showsPartsProgressively(
            phase: live, isLiveArrival: false, reduceMotion: false))
        XCTAssertFalse(BubbleArrival.showsPartsProgressively(
            phase: live, isLiveArrival: true, reduceMotion: true))
        XCTAssertFalse(BubbleArrival.shouldAnimate(
            isLiveArrival: live == .live, reduceMotion: true, alreadyArrived: false))
        let history = BubbleArrival.phaseAtMount(isLiveArrival: false)
        XCTAssertFalse(BubbleArrival.showsPartsProgressively(
            phase: history, isLiveArrival: false, reduceMotion: false))
        XCTAssertFalse(BubbleArrival.reportsArrivalDone(phase: history, isLiveArrival: false))
    }

    /// A completion after the baseline in the open conversation is
    /// live (a second segment too); the baseline's own, another
    /// conversation's, and none are history.
    func testLiveReplyIsDerivedFromTheBaseline() {
        let seen = UUID()
        let baseline = BubbleArrivalBaseline(conversationID: "chat-1", completedReplyID: seen)
        let fresh = UUID()
        func live(_ id: UUID?, in chat: String?) -> UUID? {
            BubbleArrival.liveReplyID(
                completedReplyID: id, baseline: baseline, openConversationID: chat)
        }
        XCTAssertEqual(live(fresh, in: "chat-1"), fresh)
        XCTAssertNil(live(seen, in: "chat-1"))
        XCTAssertNil(live(fresh, in: "chat-2"))
        XCTAssertNil(live(nil, in: "chat-1"))
        let secondSegment = UUID()
        XCTAssertEqual(live(secondSegment, in: "chat-1"), secondSegment)
        // A chat opened before any completion: the first one is live.
        let empty = BubbleArrivalBaseline(conversationID: "chat-1", completedReplyID: nil)
        XCTAssertEqual(
            BubbleArrival.liveReplyID(
                completedReplyID: fresh, baseline: empty, openConversationID: "chat-1"), fresh)
    }
}
