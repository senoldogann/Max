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

    func testReconnectingDropsOwnerHoldUntilAFreshAnswer() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.control(holder: .owner, runID: "r1"))

        state.apply(.reconnecting(attempt: 1))
        XCTAssertNil(state.holder)
        XCTAssertNil(state.holderRunID)
        state.apply(.frame(Self.frame()))
        XCTAssertEqual(state.display, .live)
        XCTAssertNil(state.holder)
        XCTAssertNil(state.holderRunID)

        state.apply(.control(holder: .owner, runID: "r1"))
        XCTAssertEqual(state.holder, .owner)
        XCTAssertEqual(state.holderRunID, "r1")
    }

    func testTerminalStreamEventAlsoDropsOwnerHold() {
        var state = LiveBrowserStreamState()
        state.apply(.control(holder: .owner, runID: "r1"))
        state.apply(.ended(error: nil))
        XCTAssertNil(state.holder)
        XCTAssertNil(state.holderRunID)
    }

    @MainActor
    func testSwitchingRunsDropsQueuedLocalInputWithoutOpeningAConnection() {
        let model = LiveViewModel(
            client: LiveClient(session: URLSession(configuration: .ephemeral)),
            baseURL: URL(string: "http://127.0.0.1:8770")!,
            token: "not-used", maxWidth: 640, maxHeight: 400
        )
        model.controlRunID = "r1"
        let epoch = model.controlEpoch
        let flush = Task<Void, Never> {}
        let send = Task<Void, Never> {}
        model.inputFlushTask = flush
        model.controlSendTask = send
        _ = model.inputBatcher.add([.text("local fixture text")])

        model.controlRunID = "r2"

        XCTAssertNotEqual(model.controlEpoch, epoch)
        XCTAssertTrue(model.inputBatcher.pending.isEmpty)
        XCTAssertNil(model.inputFlushTask)
        XCTAssertNil(model.controlSendTask)
        XCTAssertTrue(flush.isCancelled)
        XCTAssertTrue(send.isCancelled)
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
