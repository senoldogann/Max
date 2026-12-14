import CoreGraphics
import XCTest
@testable import MaxKit

/// The owner's input encoding for the live view, mirroring
/// `parse_control` and `remote_input.py` in the engine. The same
/// encoding serves the Mac and iPhone live views.
final class LiveRemoteInputTests: XCTestCase {

    func testTakeControlAndHandBackEncoding() throws {
        XCTAssertEqual(
            try LiveControlMessage.takeControl(runID: "r1", finishStep: false).encoded(),
            #"{"control":"owner","run_id":"r1"}"#
        )
        XCTAssertEqual(
            try LiveControlMessage.takeControl(runID: "r1", finishStep: true).encoded(),
            #"{"control":"owner","finish_step":true,"run_id":"r1"}"#
        )
        XCTAssertEqual(
            try LiveControlMessage.handBack(runID: "r1").encoded(),
            #"{"control":"agent","run_id":"r1"}"#
        )
    }

    func testInputBatchEncoding() throws {
        let events: [LiveInputEvent] = [
            .move(x: 0.5, y: 0.25),
            .down(x: 0.5, y: 0.25, button: .left, clicks: 2),
            .up(x: 0.5, y: 0.25, button: .right, clicks: 1),
            .wheel(x: 0.25, y: 0.5, deltaX: 0, deltaY: -240),
            .key("Meta+a"),
            .text("hi"),
        ]
        XCTAssertEqual(
            try LiveControlMessage.input(runID: "r1", events: events).encoded(),
            #"{"input":[{"kind":"move","x":0.5,"y":0.25},"#
                + #"{"button":"left","clicks":2,"kind":"down","x":0.5,"y":0.25},"#
                + #"{"button":"right","clicks":1,"kind":"up","x":0.5,"y":0.25},"#
                + #"{"dx":0,"dy":-240,"kind":"wheel","x":0.25,"y":0.5},"#
                + #"{"key":"Meta+a","kind":"key"},{"kind":"text","text":"hi"}],"run_id":"r1"}"#
        )
    }

    func testBatchesSplitAtTheEngineLimit() {
        let events = (0..<130).map { _ in LiveInputEvent.move(x: 0, y: 0) }
        XCTAssertEqual(liveInputBatches(events).map(\.count), [64, 64, 2])
        XCTAssertEqual(liveInputBatches([]).count, 0)
    }

    func testFractionClampsToThePicture() {
        let rect = CGRect(x: 10, y: 20, width: 200, height: 100)
        let inside = liveInputFraction(of: CGPoint(x: 110, y: 45), in: rect)
        XCTAssertEqual(inside?.x, 0.5)
        XCTAssertEqual(inside?.y, 0.25)
        // A tap in the letterbox lands on the nearest edge.
        let outside = liveInputFraction(of: CGPoint(x: -50, y: 500), in: rect)
        XCTAssertEqual(outside?.x, 0)
        XCTAssertEqual(outside?.y, 1)
        XCTAssertNil(liveInputFraction(of: .zero, in: .zero))
    }

    func testControlAnswerFoldsIntoStreamState() {
        var state = LiveBrowserStreamState()
        XCTAssertNil(state.holder)
        state.apply(.control(holder: .owner, runID: "r1"))
        XCTAssertEqual(state.holder, .owner)
        state.apply(.control(holder: .agent, runID: "r1"))
        XCTAssertEqual(state.holder, .agent)
    }
}
