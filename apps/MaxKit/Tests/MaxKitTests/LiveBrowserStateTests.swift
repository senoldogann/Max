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

    /// Task 780: the frame before idle is the stale prior picture.
    /// Idle ending before the new page's first frame waits; it does
    /// not show that picture as live again.
    func testIdleEndingWithOnlyAPriorFrameStaysWaiting() {
        var state = LiveBrowserStreamState()
        state.apply(.frame(Self.frame()))
        state.apply(.browserIdle(true))
        state.apply(.browserIdle(false))
        XCTAssertEqual(state.display, .waiting)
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

    private static func frame(sequence: UInt64 = 1) -> LiveFrame {
        LiveFrame(
            stream: .browser,
            frameType: .jpeg,
            sequence: sequence,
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

/// The decode gate behind the newest-frame rule (task 432, M50): while
/// one JPEG decodes, arrivals used to be dropped outright, so the last
/// frame before the page went still could be the one thrown away and
/// the older picture stayed up as current.
final class LiveFrameDecodeGateTests: XCTestCase {

    func testTheFirstFrameDecodesAtOnce() {
        var gate = LiveFrameDecodeGate()
        XCTAssertEqual(gate.offer(frame(1))?.sequence, 1)
        XCTAssertEqual(gate.decoding?.sequence, 1)
    }

    func testTheNewestArrivalWaitsAndDecodesNext() {
        var gate = LiveFrameDecodeGate()
        _ = gate.offer(frame(1))
        XCTAssertNil(gate.offer(frame(2)), "frame 2 waits while frame 1 decodes")
        XCTAssertNil(gate.offer(frame(3)), "frame 3 replaces frame 2 as the waiter")
        XCTAssertEqual(gate.finish()?.sequence, 3, "the newest frame decodes next, not frame 2")
        XCTAssertEqual(gate.decoding?.sequence, 3)
    }

    func testFinishWithNothingWaitingIdlesTheGate() {
        var gate = LiveFrameDecodeGate()
        _ = gate.offer(frame(1))
        XCTAssertNil(gate.finish())
        XCTAssertNil(gate.decoding)
        XCTAssertEqual(gate.offer(frame(2))?.sequence, 2, "the next frame decodes at once again")
    }

    /// Task 780: going blank resets the gate while a decode runs.
    /// That decode finishing late must not release the new page's
    /// frame, which the gate now holds.
    func testALateDecodeAfterResetDoesNotReleaseTheNewFrame() {
        var gate = LiveFrameDecodeGate()
        _ = gate.offer(frame(1))
        gate.reset()
        _ = gate.offer(frame(2))
        XCTAssertNil(gate.finish(frame(1)))
        XCTAssertEqual(gate.decoding?.sequence, 2)
    }

    func testResetForgetsTheRunningDecodeAndTheWaiter() {
        var gate = LiveFrameDecodeGate()
        _ = gate.offer(frame(1))
        _ = gate.offer(frame(2))
        gate.reset()
        XCTAssertNil(gate.decoding)
        XCTAssertNil(gate.finish(), "the old stream's waiter never decodes in the new one")
        XCTAssertEqual(gate.offer(frame(3))?.sequence, 3)
    }

    private func frame(_ sequence: UInt64) -> LiveFrame {
        LiveFrame(
            stream: .browser,
            frameType: .jpeg,
            sequence: sequence,
            captureTimestampMs: sequence,
            width: 640,
            height: 400,
            payload: Data()
        )
    }
}
