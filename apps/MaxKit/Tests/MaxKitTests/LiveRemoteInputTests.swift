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

    func testPresenceEncoding() throws {
        // Task 884: the shape `LivePresenceMessage` in the engine
        // accepts, nothing beside the one key.
        XCTAssertEqual(
            try LiveControlMessage.presence(foreground: true).encoded(),
            #"{"presence":"foreground"}"#
        )
        XCTAssertEqual(
            try LiveControlMessage.presence(foreground: false).encoded(),
            #"{"presence":"background"}"#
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
        XCTAssertEqual(state.holderRunID, "r1")
        state.apply(.control(holder: .agent, runID: "r1"))
        XCTAssertEqual(state.holder, .agent)
        // The stream ending hands the run back: nobody holds it here.
        state.apply(.control(holder: .owner, runID: "r1"))
        state.applyStreamEnded()
        XCTAssertNil(state.holder)
        XCTAssertNil(state.holderRunID)
    }

    func testInputTravelsOnlyWhileTheOwnerHoldsTheNamedRun() {
        XCTAssertTrue(
            liveInputAllowed(available: true, holder: .owner, holderRunID: "r1", runID: "r1")
        )
        XCTAssertFalse(
            liveInputAllowed(available: true, holder: .agent, holderRunID: "r1", runID: "r1")
        )
        XCTAssertFalse(
            liveInputAllowed(available: true, holder: .owner, holderRunID: "r2", runID: "r1")
        )
        XCTAssertFalse(
            liveInputAllowed(available: false, holder: .owner, holderRunID: "r1", runID: "r1")
        )
        XCTAssertFalse(
            liveInputAllowed(available: true, holder: .owner, holderRunID: "r1", runID: nil)
        )
        XCTAssertTrue(
            liveCanTakeControl(available: true, holder: nil, holderRunID: nil, runID: "r1")
        )
        XCTAssertFalse(
            liveCanTakeControl(available: true, holder: .owner, holderRunID: "r1", runID: "r1")
        )
        XCTAssertFalse(
            liveCanTakeControl(available: false, holder: nil, holderRunID: nil, runID: "r1")
        )
    }

    func testOldViewerCaptureCannotSendToANewRun() {
        XCTAssertTrue(liveCaptureMatchesRun(capturedRunID: "previous", currentRunID: "previous"))
        XCTAssertFalse(liveCaptureMatchesRun(capturedRunID: "previous", currentRunID: "next"))
        XCTAssertFalse(liveCaptureMatchesRun(capturedRunID: "previous", currentRunID: nil))
    }

    func testMacKeyPressesMapToTextAndChords() {
        // Plain typing is text, so letters outside the key spelling
        // (Turkish ones) reach the page as typed.
        XCTAssertEqual(
            liveKeyEvent(characters: "ş", ignoringModifiers: "ş", keyCode: 1, modifiers: []),
            .text("ş")
        )
        XCTAssertEqual(
            liveKeyEvent(characters: "A", ignoringModifiers: "a", keyCode: 0, modifiers: [.shift]),
            .text("A")
        )
        XCTAssertEqual(
            liveKeyEvent(characters: "a", ignoringModifiers: "a", keyCode: 0, modifiers: [.meta]),
            .key("Meta+a")
        )
        XCTAssertEqual(
            liveKeyEvent(
                characters: "\t", ignoringModifiers: "\t", keyCode: 48, modifiers: [.shift]
            ),
            .key("Shift+Tab")
        )
        XCTAssertEqual(
            liveKeyEvent(characters: "\r", ignoringModifiers: "\r", keyCode: 36, modifiers: []),
            .key("Enter")
        )
        XCTAssertEqual(
            liveKeyEvent(
                characters: "", ignoringModifiers: "", keyCode: 123, modifiers: [.shift]
            ),
            .key("Shift+ArrowLeft")
        )
        XCTAssertEqual(
            liveKeyEvent(characters: " ", ignoringModifiers: " ", keyCode: 49, modifiers: [.shift]),
            .text(" ")
        )
        // A shortcut the spelling cannot carry sends nothing.
        XCTAssertNil(
            liveKeyEvent(characters: "ş", ignoringModifiers: "ş", keyCode: 1, modifiers: [.meta])
        )
    }

    func testKeyboardFieldChangesBecomeBackspacesAndText() {
        XCTAssertEqual(liveTextDeltaEvents(from: "", to: "hi"), [.text("hi")])
        XCTAssertEqual(
            liveTextDeltaEvents(from: "hi", to: "h"),
            [.key("Backspace")]
        )
        XCTAssertEqual(
            liveTextDeltaEvents(from: "teh", to: "the"),
            [.key("Backspace"), .key("Backspace"), .text("he")]
        )
        XCTAssertEqual(liveTextDeltaEvents(from: "same", to: "same"), [])
    }

    func testTapDragAndWheelMapping() {
        XCTAssertEqual(
            liveTapEvents(x: 0.5, y: 0.25),
            [
                .move(x: 0.5, y: 0.25),
                .down(x: 0.5, y: 0.25, button: .left, clicks: 1),
                .up(x: 0.5, y: 0.25, button: .left, clicks: 1),
            ]
        )
        var drag = LiveDragCapture(button: .right, clicks: 2)
        XCTAssertEqual(drag.move(x: 0, y: 0), [])
        XCTAssertEqual(
            drag.begin(x: 0.1, y: 0.2),
            [.move(x: 0.1, y: 0.2), .down(x: 0.1, y: 0.2, button: .right, clicks: 2)]
        )
        XCTAssertEqual(drag.move(x: 0.3, y: 0.4), [.move(x: 0.3, y: 0.4)])
        XCTAssertEqual(
            drag.end(x: 0.3, y: 0.4),
            [.up(x: 0.3, y: 0.4, button: .right, clicks: 2)]
        )
        XCTAssertEqual(drag.end(x: 0.3, y: 0.4), [])
        XCTAssertEqual(
            liveWheelEvent(x: 0.5, y: 0.5, deltaX: 0, deltaY: 99_999),
            .wheel(x: 0.5, y: 0.5, deltaX: 0, deltaY: 4000)
        )
        XCTAssertNil(liveWheelEvent(x: 0.5, y: 0.5, deltaX: 0, deltaY: 0))
    }

    func testBatcherHandsOutFullBatchesAndFlushesTheRest() {
        var batcher = LiveInputBatcher()
        let moves = (0..<70).map { _ in LiveInputEvent.move(x: 0, y: 0) }
        XCTAssertEqual(batcher.add(moves).map(\.count), [64])
        XCTAssertEqual(batcher.pending.count, 6)
        XCTAssertEqual(batcher.flush().map(\.count), [6])
        XCTAssertEqual(batcher.flush().count, 0)
    }

    func testPictureRectIsTheLetterboxedPicture() {
        let rect = livePictureRect(
            imageSize: CGSize(width: 1600, height: 1000),
            in: CGRect(x: 0, y: 0, width: 400, height: 400)
        )
        XCTAssertEqual(rect, CGRect(x: 0, y: 75, width: 400, height: 250))
        XCTAssertNil(livePictureRect(imageSize: .zero, in: CGRect(x: 0, y: 0, width: 1, height: 1)))
    }

    func testInputRefusalIsNotAStreamFailure() {
        XCTAssertTrue(
            LiveClient.isInputRefusal(
                #"{"error":"the held page cannot take input right now"}"#
            )
        )
        XCTAssertTrue(
            LiveClient.isInputRefusal(
                #"{"error":"the run is not held by this connection"}"#
            )
        )
        XCTAssertFalse(LiveClient.isInputRefusal(#"{"error":"boom"}"#))
        XCTAssertFalse(
            LiveClient.isInputRefusal(
                #"{"code":"screen_recording_required","error":"x"}"#
            )
        )
    }

    func testPresenceRefusalFromAnOldEngineIsDropped() {
        // Task 884: an engine that predates LivePresenceMessage answers
        // a presence report with this uncoded error and keeps the socket
        // open; the client drops it, so no banner or state change.
        XCTAssertTrue(
            LiveClient.isPresenceRefusal(
                #"{"error":"expected watch browser, watch desktop, request key frame, stop, control, or input"}"#
            )
        )
        XCTAssertFalse(LiveClient.isPresenceRefusal(#"{"error":"boom"}"#))
        XCTAssertFalse(
            LiveClient.isPresenceRefusal(
                #"{"code":"x","error":"expected watch browser, watch desktop, request key frame, stop, control, or input"}"#
            )
        )
    }
}
