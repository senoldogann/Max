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
}
