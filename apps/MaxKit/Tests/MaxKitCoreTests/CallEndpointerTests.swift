import Foundation
import XCTest
@testable import MaxKitCore
/// Endpointing for a spoken call (task 618 slice 2b): candidate duck,
/// confirmed onset with pre-roll, hangover turn end. Frames are 20 ms;
/// levels are dBFS after echo cancellation. No audio runs here.
final class CallEndpointerTests: XCTestCase {
    private struct Timed: Equatable {
        var event: CallEndpointEvent
        var atMilliseconds: Int
    }
    /// Feeds runs of (level, frame count, maxPlaying) and times events.
    private func run(
        _ runs: [(Double, Int, Bool)], endpointer: inout CallEndpointer
    ) -> [Timed] {
        var timed: [Timed] = []
        var now = 0
        for (level, count, playing) in runs {
            for _ in 0..<count {
                now += 20
                let frame = CallAudioFrame(
                    levelDB: level, milliseconds: 20, maxPlaying: playing)
                timed += endpointer.feed(frame).map { Timed(event: $0, atMilliseconds: now) }
            }
        }
        return timed
    }
    private func run(_ runs: [(Double, Int, Bool)]) -> [Timed] {
        var endpointer = CallEndpointer()
        return run(runs, endpointer: &endpointer)
    }

    func testSpeechOnsetsWithFullPreRollAndEndsAfterTheHangover() {
        let events = run([(-65, 50, false), (-25, 30, false), (-65, 50, false)])
        XCTAssertEqual(
            events,
            [
                Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 1260),
                Timed(event: .ownerTurnEnded(speechMilliseconds: 600), atMilliseconds: 2400),
            ])
    }

    func testBargeInDucksWithinBudgetAndOnsetsWithinTheStopBudget() {
        // Max playing from the start; the owner starts at 500 ms.
        let events = run([(-65, 25, true), (-25, 20, true)])
        XCTAssertEqual(
            events,
            [
                Timed(event: .duckPlayback, atMilliseconds: 620),
                Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 760),
            ])
        // Duck 120 ms and onset 260 ms after speech starts: inside the
        // 250 ms duck and 400 ms full-stop budgets.
    }

    func testACoughDucksAndUnducksWithoutStartingATurn() {
        XCTAssertEqual(
            run([(-65, 25, true), (-15, 7, true), (-65, 10, true)]),
            [
                Timed(event: .duckPlayback, atMilliseconds: 620),
                Timed(event: .unduckPlayback, atMilliseconds: 720),
            ])
        XCTAssertEqual(run([(-65, 25, false), (-15, 7, false), (-65, 10, false)]), [])
        // A door slam is louder and shorter still: not even a duck.
        XCTAssertEqual(run([(-65, 25, true), (-5, 3, true), (-65, 10, true)]), [])
    }

    func testEchoResidualNeverOnsetsWhileMaxPlays() {
        // 14 dB over the floor: speech when Max is silent, echo
        // residual when Max plays, so the playing bar is higher.
        XCTAssertEqual(run([(-60, 25, true), (-46, 40, true)]), [])
        XCTAssertEqual(
            run([(-60, 25, false), (-46, 40, false)]),
            [Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 760)])
    }

    func testSteadyRoomNoiseIsTheFloorNotATurn() {
        let events = run([(-40, 100, false), (-25, 30, false), (-40, 50, false)])
        XCTAssertEqual(
            events,
            [
                Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 2260),
                Timed(event: .ownerTurnEnded(speechMilliseconds: 600), atMilliseconds: 3400),
            ])
    }

    func testShortPausesAndGapsDoNotEndOrPreventATurn() {
        // A 300 ms pause mid-turn, then more speech: one turn.
        XCTAssertEqual(
            run([(-65, 25, false), (-25, 25, false), (-65, 15, false),
                 (-25, 25, false), (-65, 45, false)]),
            [
                Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 760),
                Timed(event: .ownerTurnEnded(speechMilliseconds: 1000), atMilliseconds: 2600),
            ])
        // A 40 ms gap inside the candidate (a plosive) still onsets.
        XCTAssertEqual(
            run([(-65, 25, false), (-25, 5, false), (-65, 2, false), (-25, 15, false)]),
            [Timed(event: .speechOnset(preRollMilliseconds: 300), atMilliseconds: 800)])
    }

    func testResetHandsBackADuckAndDropsTheCandidate() {
        var endpointer = CallEndpointer()
        let events = run([(-65, 25, true), (-25, 8, true)], endpointer: &endpointer)
        XCTAssertEqual(events, [Timed(event: .duckPlayback, atMilliseconds: 620)])
        XCTAssertEqual(endpointer.reset(), [.unduckPlayback])
        // The floor survives the reset, so the next barge-in just works,
        // with only the candidate's own audio as pre-roll.
        XCTAssertEqual(
            run([(-25, 20, true)], endpointer: &endpointer),
            [
                Timed(event: .duckPlayback, atMilliseconds: 120),
                Timed(event: .speechOnset(preRollMilliseconds: 260), atMilliseconds: 260),
            ])
    }
}
