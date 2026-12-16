import AVFoundation
import XCTest
@testable import MaxKit

/// The reply speaker takes the audio session over as playback before it
/// speaks (task 580; owner report 2026-12-14: "we sent a message by
/// dictation and the agent did not speak"). Dictation leaves the shared
/// session in the record category and the default category is muted by
/// the silent switch, so the first enqueue after a dictation stop must
/// set the playback category before the first utterance. The session and
/// the synthesizer record instead of sounding.
@MainActor
final class ReplySpeakerTests: XCTestCase {

    func testFirstEnqueueActivatesPlaybackBeforeSpeaking() {
        let log = EventLog()
        let speaker = makeSpeaker(log: log)
        // Dictation just stopped: the shared session is still .record.
        log.events.append("dictation stopped")

        speaker.enqueue("Merhaba.", language: "tr-TR")
        speaker.enqueue("Uçuş hazır.", language: "tr-TR")

        XCTAssertEqual(
            log.events,
            ["dictation stopped", "activate playback", "speak Merhaba.", "speak Uçuş hazır."])
        XCTAssertTrue(speaker.isSpeaking)
    }

    func testSessionIsHandedBackWhenTheLastSentenceFinishes() {
        let log = EventLog()
        let synthesizer = RecordingSynthesizer(log: log)
        let speaker = ReplySpeaker(
            synthesizer: synthesizer, audioSession: RecordingAudioSession(log: log))
        speaker.enqueue("One.", language: "en-US")
        speaker.enqueue("Two.", language: "en-US")

        synthesizer.finishNext()
        XCTAssertEqual(log.events.filter { $0 == "deactivate playback" }, [])
        synthesizer.finishNext()

        XCTAssertEqual(log.events.last, "deactivate playback")
        XCTAssertFalse(speaker.isSpeaking)
    }

    func testStopDeactivatesAndLateCallbacksDoNotSpeakAgain() {
        let log = EventLog()
        let synthesizer = RecordingSynthesizer(log: log)
        let speaker = ReplySpeaker(
            synthesizer: synthesizer, audioSession: RecordingAudioSession(log: log))
        speaker.enqueue("One.", language: "en-US")

        speaker.stop()
        // The cancelled utterance's late callback changes nothing.
        synthesizer.finishNext()

        XCTAssertEqual(
            log.events,
            ["activate playback", "speak One.", "stop speaking", "deactivate playback"])
        XCTAssertFalse(speaker.isSpeaking)
    }

    func testInterruptionStopsSpeechAndDropsSentencesUntilItEnds() {
        let log = EventLog()
        let session = RecordingAudioSession(log: log)
        let speaker = ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log), audioSession: session)
        speaker.enqueue("One.", language: "en-US")

        session.onInterruptionBegan?()
        speaker.enqueue("During the call.", language: "en-US")
        session.onInterruptionEnded?()
        speaker.enqueue("After the call.", language: "en-US")

        XCTAssertEqual(
            log.events,
            [
                "activate playback", "speak One.", "stop speaking", "deactivate playback",
                "activate playback", "speak After the call.",
            ])
    }

    func testLostRouteStopsSpeechUntilARouteReturns() {
        let log = EventLog()
        let session = RecordingAudioSession(log: log)
        let speaker = ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log), audioSession: session)
        speaker.enqueue("One.", language: "en-US")

        session.onRouteLost?()
        speaker.enqueue("On the loudspeaker.", language: "en-US")
        session.onRouteAvailable?()
        speaker.enqueue("On headphones again.", language: "en-US")

        XCTAssertEqual(
            log.events,
            [
                "activate playback", "speak One.", "stop speaking", "deactivate playback",
                "activate playback", "speak On headphones again.",
            ])
    }

    /// Task 787: the causes hold separately, so a call ending does not
    /// release speech while the headphones are still missing.
    func testCallEndingDoesNotClearTheLostRouteHold() {
        let log = EventLog()
        let session = RecordingAudioSession(log: log)
        let speaker = ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log), audioSession: session)
        speaker.enqueue("One.", language: "en-US")

        session.onRouteLost?()
        session.onInterruptionBegan?()
        session.onInterruptionEnded?()
        speaker.enqueue("On the loudspeaker.", language: "en-US")
        session.onRouteAvailable?()
        speaker.enqueue("On headphones again.", language: "en-US")

        XCTAssertEqual(
            log.events,
            [
                "activate playback", "speak One.", "stop speaking", "deactivate playback",
                "stop speaking", "activate playback", "speak On headphones again.",
            ])
    }

    /// Task 787, the other way round: a route returning does not
    /// release speech while the call still holds it.
    func testRouteReturningDoesNotClearTheInterruptionHold() {
        let log = EventLog()
        let session = RecordingAudioSession(log: log)
        let speaker = ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log), audioSession: session)
        speaker.enqueue("One.", language: "en-US")

        session.onInterruptionBegan?()
        session.onRouteLost?()
        session.onRouteAvailable?()
        speaker.enqueue("During the call.", language: "en-US")
        session.onInterruptionEnded?()
        speaker.enqueue("After the call.", language: "en-US")

        XCTAssertEqual(
            log.events,
            [
                "activate playback", "speak One.", "stop speaking", "deactivate playback",
                "stop speaking", "activate playback", "speak After the call.",
            ])
    }

    func testFailedActivationStillTriesToSpeak() {
        let log = EventLog()
        let session = RecordingAudioSession(log: log)
        session.activationError = NSError(domain: "test", code: 1)
        let speaker = ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log), audioSession: session)

        speaker.enqueue("One.", language: "en-US")
        speaker.stop()

        XCTAssertEqual(log.events, ["activate playback", "speak One.", "stop speaking"])
    }

    func testDuckHoldsTheVoiceAndUnduckResumesIt() {
        let log = EventLog()
        let speaker = makeSpeaker(log: log)
        speaker.duck()
        speaker.enqueue("One.", language: "en-US")
        speaker.duck()
        speaker.duck()
        speaker.unduck()
        speaker.unduck()
        speaker.duck()
        speaker.stop()
        speaker.unduck()
        XCTAssertEqual(
            log.events,
            [
                "activate playback", "speak One.", "pause speaking", "continue speaking",
                "pause speaking", "stop speaking", "deactivate playback",
            ])
    }

    private func makeSpeaker(log: EventLog) -> ReplySpeaker {
        ReplySpeaker(
            synthesizer: RecordingSynthesizer(log: log),
            audioSession: RecordingAudioSession(log: log))
    }
}

/// The shared order of session and synthesizer events.
@MainActor
private final class EventLog {
    var events: [String] = []
}

@MainActor
private final class RecordingAudioSession: ReplyAudioSessionControlling {
    var onInterruptionBegan: (@MainActor () -> Void)?
    var onInterruptionEnded: (@MainActor () -> Void)?
    var onRouteLost: (@MainActor () -> Void)?
    var onRouteAvailable: (@MainActor () -> Void)?
    var activationError: Error?
    private let log: EventLog

    init(log: EventLog) {
        self.log = log
    }

    func activatePlayback() throws {
        log.events.append("activate playback")
        if let activationError { throw activationError }
    }

    func deactivatePlayback() {
        log.events.append("deactivate playback")
    }
}

@MainActor
private final class RecordingSynthesizer: ReplySynthesizing {
    var onUtteranceFinished: (@MainActor (ObjectIdentifier) -> Void)?
    private let log: EventLog
    private var spoken: [AVSpeechUtterance] = []

    init(log: EventLog) {
        self.log = log
    }

    func speak(_ utterance: AVSpeechUtterance) {
        spoken.append(utterance)
        log.events.append("speak \(utterance.speechString)")
    }

    func stopSpeaking() {
        log.events.append("stop speaking")
    }

    func pauseSpeaking() {
        log.events.append("pause speaking")
    }

    func continueSpeaking() {
        log.events.append("continue speaking")
    }

    /// The oldest utterance finishes (or its cancel callback arrives).
    func finishNext() {
        guard !spoken.isEmpty else { return }
        onUtteranceFinished?(ObjectIdentifier(spoken.removeFirst()))
    }
}
