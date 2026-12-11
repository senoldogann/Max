import Foundation
import XCTest
@testable import MaxKit

/// The idle decision is a pure fold over stream events: no timer, no socket.
final class LiveBrowserStateTests: XCTestCase {

    func testStartsWaiting() {
        XCTAssertEqual(LiveBrowserStreamState().display, .waiting)
    }

    func testFrameShowsLive() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        XCTAssertEqual(state.display, .live)
    }

    func testIdleReportShowsIdle() {
        var state = LiveBrowserStreamState()
        state.apply(.browserIdle(true))
        XCTAssertEqual(state.display, .idle)
    }

    func testIdleWinsOverAStaleFrame() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        XCTAssertEqual(state.display, .idle)
    }

    func testFrameAfterIdleShowsLiveAgain() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        state.apply(.frame(Self.frame()))
        XCTAssertEqual(state.display, .live)
    }

    func testIdleEndingWithoutAFrameStaysWaiting() {
        var state = LiveBrowserStreamState()
        state.apply(.browserIdle(true))
        state.apply(.browserIdle(false))
        XCTAssertEqual(state.display, .waiting)
    }

    func testIdleEndingWithAFrameShowsLive() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        state.apply(.browserIdle(false))
        XCTAssertEqual(state.display, .live)
    }

    func testStreamEndingShowsEndedNotLive() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.applyStreamEnded()
        XCTAssertEqual(state.display, .ended)
    }

    func testEndedWinsOverIdleAndFrame() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        state.applyStreamEnded()
        XCTAssertEqual(state.display, .ended)
    }

    func testFrameAfterEndedShowsLiveAgain() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.applyStreamEnded()
        state.apply(.frame(Self.frame()))
        XCTAssertEqual(state.display, .live)
    }

    private static func frame() -> LiveFrame {
        LiveFrame(
            stream: .browser,
            frameType: .jpeg,
            sequence: 1,
            captureTimestampMs: 1,
            width: 640,
            height: 400,
            payload: Data()
        )
    }
}
