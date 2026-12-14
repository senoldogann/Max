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

    func testReconnectingShowsReconnecting() {
        var state = LiveBrowserStreamState()
        state.apply(.reconnecting(attempt: 1))
        XCTAssertEqual(state.display, .reconnecting)
    }

    func testReconnectingWinsOverAStaleFrame() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 2))
        XCTAssertEqual(state.display, .reconnecting)
    }

    func testAFrameAfterReconnectingShowsLiveAgain() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 1))
        state.apply(.frame(Self.frame()))
        XCTAssertEqual(state.display, .live)
    }

    func testAnIdleReportAfterReconnectingShowsIdle() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 1))
        state.apply(.browserIdle(true))
        XCTAssertEqual(state.display, .idle)
    }

    func testTerminalErrorAfterReconnectingIsShown() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 1))
        state.apply(.ended(error: "maxd rejected the device token"))
        XCTAssertEqual(state.display, .ended(error: "maxd rejected the device token"))
    }

    func testNormalCloseAfterReconnectingIsEnded() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 1))
        state.apply(.ended(error: nil))
        XCTAssertEqual(state.display, .ended(error: nil))
    }

    func testAFrameAfterEndingShowsLiveAgain() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.reconnecting(attempt: 1))
        state.apply(.ended(error: "maxd rejected the device token"))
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

    func testStreamEndingShowsEndedNotLive() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.applyStreamEnded()
        XCTAssertEqual(state.display, .ended(error: nil))
    }

    func testEndedWinsOverIdleAndFrame() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        state.applyStreamEnded()
        XCTAssertEqual(state.display, .ended(error: nil))
    }
}
