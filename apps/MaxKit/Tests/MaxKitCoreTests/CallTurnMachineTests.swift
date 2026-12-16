import Foundation
import XCTest
@testable import MaxKitCore
/// The pure turn-taking machine for a spoken call (task 618 slice 2a):
/// turn x work x connection, with barge-in, mute, interruption and named
/// failures. No audio runs here; adapters feed the events.
final class CallTurnMachineTests: XCTestCase {
    private func apply(
        _ events: [CallTurnEvent], from state: CallTurnState = CallTurnState()
    ) -> (state: CallTurnState, effects: [CallTurnEffect]) {
        var current = state
        var effects: [CallTurnEffect] = []
        for event in events {
            let step = callTurnTransition(current, event)
            current = step.state
            effects += step.effects
        }
        return (current, effects)
    }
    private var listening: CallTurnState {
        apply([.startRequested(byOwner: true), .started]).state
    }
    func testOnlyTheOwnerHandStartsACall() {
        let scheduled = apply([.startRequested(byOwner: false), .started])
        XCTAssertEqual(scheduled.state.turn, .idle)
        XCTAssertEqual(scheduled.effects, [])
        let started = apply([.startRequested(byOwner: true), .started])
        XCTAssertEqual(started.state.turn, .listening)
        XCTAssertEqual(started.effects, [.startCapture])
    }
    func testAFullTurnRoundTrip() {
        let speaking = apply([.speechOnset], from: listening)
        XCTAssertEqual(speaking.state.turn, .ownerSpeaking)
        let thinking = apply([.ownerTurnEnded], from: speaking.state)
        XCTAssertEqual(thinking.state.turn, .thinking)
        let answering = apply([.replyAudioStarted], from: thinking.state)
        XCTAssertEqual(answering.state.turn, .maxSpeaking)
        let drained = apply([.playbackDrained], from: answering.state)
        XCTAssertEqual(drained.state.turn, .listening)
    }
    func testBargeInDucksDropsTheTailAndKeepsWorkRunning() {
        let working = apply(
            [.speechOnset, .ownerTurnEnded, .workStarted, .replyAudioStarted],
            from: listening
        ).state
        let barged = apply([.speechOnset], from: working)
        XCTAssertEqual(barged.state.turn, .ownerSpeaking)
        XCTAssertEqual(barged.state.work, .working)
        XCTAssertEqual(barged.effects, [.duckPlayback, .stopPlaybackAndDropQueue, .markHeardOnlyWhatPlayed])
    }
    func testSpeakingWhileThinkingCancelsThePendingReply() {
        let thinking = apply([.speechOnset, .ownerTurnEnded], from: listening).state
        let again = apply([.speechOnset], from: thinking)
        XCTAssertEqual(again.state.turn, .ownerSpeaking)
        XCTAssertEqual(again.effects, [.cancelPendingReply])
    }
    func testStopSpeakingStopsTheVoiceNeverTheWork() {
        let speaking = apply(
            [.workStarted, .replyAudioStarted], from: listening
        ).state
        XCTAssertEqual(speaking.turn, .maxSpeaking)
        let stopped = apply([.stopSpeaking], from: speaking)
        XCTAssertEqual(stopped.state.turn, .listening)
        XCTAssertEqual(stopped.state.work, .working)
        XCTAssertEqual(stopped.effects, [.stopPlaybackAndDropQueue, .markHeardOnlyWhatPlayed])
    }
    func testWorkAndApprovalMoveWithoutTouchingTheTurn() {
        let waiting = apply(
            [.workStarted, .approvalWaiting, .speechOnset], from: listening
        ).state
        XCTAssertEqual(waiting.work, .approvalWaiting)
        XCTAssertEqual(waiting.turn, .ownerSpeaking)
        let done = apply([.approvalResolved, .workFinished], from: waiting).state
        XCTAssertEqual(done.work, .none)
        XCTAssertEqual(done.turn, .ownerSpeaking)
    }
    func testMuteStopsCaptureAndSpeechOnsetIsIgnored() {
        let muted = apply([.speechOnset, .mute], from: listening)
        XCTAssertEqual(muted.state.connection, .muted)
        XCTAssertEqual(muted.state.turn, .listening)
        XCTAssertEqual(muted.effects, [.stopCapture, .discardPreRoll])
        let onset = apply([.speechOnset], from: muted.state)
        XCTAssertEqual(onset.state, muted.state)
        let unmuted = apply([.unmute], from: muted.state)
        XCTAssertEqual(unmuted.state.connection, .connected)
        XCTAssertEqual(unmuted.effects, [.startCapture])
    }
    func testInterruptionResumesOnlyOnTheOwnerTap() {
        let speaking = apply([.replyAudioStarted], from: listening)
        let interrupted = apply([.interrupted], from: speaking.state)
        XCTAssertEqual(interrupted.state.connection, .interrupted)
        XCTAssertEqual(interrupted.state.turn, .listening)
        XCTAssertEqual(interrupted.effects, [.stopPlaybackAndDropQueue, .stopCapture])
        // Room speech and a reply cannot resume it; only the tap can.
        let room = apply([.speechOnset, .replyAudioStarted], from: interrupted.state)
        XCTAssertEqual(room.state, interrupted.state)
        let resumed = apply([.resumeTapped], from: interrupted.state)
        XCTAssertEqual(resumed.state.connection, .connected)
        XCTAssertEqual(resumed.effects, [.startCapture])
    }
    func testDropStopsEverythingAndResumeReturnsToListening() {
        let thinking = apply(
            [.speechOnset, .ownerTurnEnded, .dropped], from: listening
        )
        XCTAssertEqual(thinking.state.connection, .dropped)
        XCTAssertEqual(thinking.effects, [.stopPlaybackAndDropQueue, .stopCapture, .offerFallbackLaneOrEnd])
        let resumed = apply([.resumed], from: thinking.state)
        XCTAssertEqual(resumed.state.connection, .connected)
        XCTAssertEqual(resumed.state.turn, .listening)
        XCTAssertEqual(resumed.effects, [.startCapture])
    }
    func testTimeoutsEndInNamedFailuresNeverSilence() {
        let start = apply([.startRequested(byOwner: true), .startingTimedOut])
        XCTAssertEqual(start.state.turn, .ending)
        XCTAssertEqual(start.effects, [.announceFailure(.startTimedOut), .endCall(.startTimedOut)])
        let thinking = apply(
            [.speechOnset, .ownerTurnEnded, .thinkingTimedOut], from: listening
        )
        XCTAssertEqual(thinking.state.turn, .listening)
        XCTAssertEqual(thinking.effects, [.announceFailure(.replyTimedOut)])
        let working = apply([.workStarted, .workingTimedOut], from: listening)
        XCTAssertEqual(working.state.work, .none)
        XCTAssertEqual(working.effects, [.announceFailure(.workTimedOut)])
    }
    func testIdleExpiryKeepsItsOwnVerdict() {
        for verdict in [CallVerdict.heardNothing, .silentMicrophone, .laneNeverAnswered] {
            let ended = apply([.idleExpired(verdict)], from: listening)
            XCTAssertEqual(ended.state.turn, .ending)
            XCTAssertEqual(ended.effects.last, .endCall(verdict))
        }
    }
    func testEndResetsAndLateEventsCannotResurrectTheCall() {
        let speaking = apply([.workStarted, .replyAudioStarted], from: listening).state
        let ending = apply([.endRequested], from: speaking)
        XCTAssertEqual(ending.state.turn, .ending)
        XCTAssertEqual(ending.effects, [.stopPlaybackAndDropQueue, .stopCapture, .endCall(.endedByOwner)])
        let late = apply([.speechOnset, .replyAudioStarted, .workStarted], from: ending.state)
        XCTAssertEqual(late.state, ending.state)
        let ended = apply([.ended], from: ending.state)
        XCTAssertEqual(ended.state, CallTurnState())
    }
    func testStartFailureAndReplyWithoutAudio() {
        let failed = apply([.startRequested(byOwner: true), .startFailed])
        XCTAssertEqual(failed.state.turn, .ending)
        XCTAssertEqual(failed.effects, [.endCall(.startFailed)])
        let quiet = apply(
            [.speechOnset, .ownerTurnEnded, .replyFinishedWithoutAudio],
            from: listening
        )
        XCTAssertEqual(quiet.state.turn, .listening)
    }
    func testSecretCardHoldsMuteUntilItCloses() {
        let opened = apply([.secretCardOpened], from: listening)
        XCTAssertEqual(opened.state.connection, .muted)
        XCTAssertEqual(opened.effects, [.stopCapture, .discardPreRoll, .announceTypeTheSecret])
        let refused = apply([.unmute, .speechOnset], from: opened.state)
        XCTAssertEqual(refused.state, opened.state)
        let closed = apply([.secretCardClosed, .unmute], from: opened.state)
        XCTAssertEqual(closed.state.connection, .connected)
    }
    func testMuteSurvivesInterruptionAndApprovalIsAnnounced() {
        let waiting = apply([.workStarted, .approvalWaiting], from: listening)
        XCTAssertEqual(waiting.effects, [.announceApprovalWaiting])
        let muted = apply([.mute, .interrupted, .resumeTapped], from: waiting.state)
        XCTAssertEqual(muted.state.connection, .muted)
        XCTAssertEqual(muted.state.work, .approvalWaiting)
        // Work in flight is not idle, and a second start is refused.
        let idle = apply([.idleExpired(.heardNothing)], from: waiting.state)
        XCTAssertEqual(idle.state, waiting.state)
        let again = apply([.startRequested(byOwner: true)], from: listening)
        XCTAssertEqual(again.state, listening)
    }
}
