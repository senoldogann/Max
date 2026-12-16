import Foundation
import XCTest
@testable import MaxKit

/// One dictation at a time, from the first tap to the final text: a second tap while the
/// start or the finish is in flight starts nothing and finalizes nothing, and a recording
/// shows the avatar's voice_live state. The microphone and the recognizer are a fake
/// that holds the first permission answer or the first finish until the test releases it.
@MainActor
final class DictationPhaseTests: XCTestCase {

    /// Found by the state machine audit (M99): the state stayed idle across the start's
    /// awaits, so a second tap began a second capture that replaced the first one.
    func testSecondTapWhileStartingStartsNoSecondRecording() async {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        let firstTap = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)

        await session.toggleDictation()
        capturing.answerFirstMicrophoneRequest(granted: true)
        await firstTap.value

        XCTAssertEqual(capturing.microphoneRequests, 1)
        XCTAssertEqual(capturing.captures.count, 1)
        XCTAssertEqual(session.dictation.state, .recording)
        XCTAssertNil(session.dictationError)
    }

    /// Found by the state machine audit (M99): the state stayed recording while the stop
    /// finalized, so a second tap finalized the same analyzer again.
    func testSecondTapWhileFinishingFinalizesOnce() async throws {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        session.setDraft("note:")
        let tapToStart = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tapToStart.value
        let capture = try XCTUnwrap(capturing.captures.first)
        capture.recognize(DictationPiece(text: "buy milk", isFinal: true))

        let tapToStop = Task { await session.toggleDictation() }
        await signal(capture.firstFinish)
        await session.toggleDictation()
        capture.endFirstFinish()
        await tapToStop.value

        XCTAssertEqual(capture.finishCount, 1)
        XCTAssertNil(session.dictationError)
        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertEqual(session.draft, "note: buy milk")
    }

    /// Found by the state machine audit (N-G-2): only a spoken reply fed voice_live, while
    /// the motion doc names push-to-talk dictation too.
    func testRecordingShowsVoiceLive() async {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        session.connection = .live
        XCTAssertEqual(session.avatarState, .idle)

        let tapToStart = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tapToStart.value
        XCTAssertEqual(session.avatarState, .voiceLive)

        capturing.captures.first?.endFirstFinish()
        await session.toggleDictation()
        XCTAssertEqual(session.avatarState, .idle)
    }

    /// A start that fails after it claimed the phase gives the phase back, so a denied
    /// microphone leaves the mic usable: the next tap asks for the microphone again.
    func testDeniedMicrophoneLeavesDictationIdle() async {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        let firstTap = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: false)
        await firstTap.value

        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertEqual(session.dictationError, .microphoneDenied)
        await session.toggleDictation()
        XCTAssertEqual(capturing.microphoneRequests, 2)
    }

    /// A finish that throws cancels the capture, so its pieces end even when the
    /// recognizer would never end them: the phase returns to idle, the failure shows, and
    /// the draft keeps the text finalized before it.
    func testFailedFinishCancelsTheCaptureAndReturnsToIdle() async throws {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        session.setDraft("note:")
        let tapToStart = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tapToStart.value
        let capture = try XCTUnwrap(capturing.captures.first)
        capture.recognize(DictationPiece(text: "buy milk", isFinal: true))
        capture.failFinish(with: FakeFinishError())

        let tapToStop = Task { await session.toggleDictation() }
        await signal(capture.finishFailed)
        XCTAssertEqual(capture.cancelCount, 1)
        // Ends the pieces when the cancel above did not, so a regression fails here
        // instead of hanging in the stop.
        capture.endPieces()
        await tapToStop.value

        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertEqual(session.dictationError, .stopFailed(FakeFinishError().localizedDescription))
        XCTAssertEqual(session.draft, "note: buy milk")
    }

    /// Found by dot's audit (task 728, item 4): discarding the session
    /// while the microphone request was held let the start finish into a
    /// recording nobody owned. The held start abandons instead.
    func testDiscardWhileMicrophoneHeldStartsNoCapture() async {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        let tap = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)

        session.stopWatching()
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tap.value

        XCTAssertEqual(capturing.captures.count, 0)
        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertNil(session.dictationError)
    }

    /// Task 728, item 4: discarding the session mid-recording cancels
    /// the capture, so the replaced session never keeps the microphone;
    /// the words already mirrored into the draft stay.
    func testDiscardWhileRecordingCancelsCapture() async throws {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        session.setDraft("note:")
        let tap = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tap.value
        let capture = try XCTUnwrap(capturing.captures.first)
        capture.recognize(DictationPiece(text: "buy milk", isFinal: true))
        await waitForDraft(session, "note: buy milk")

        session.stopWatching()

        XCTAssertEqual(capture.cancelCount, 1)
        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertEqual(session.draft, "note: buy milk")
        XCTAssertNil(session.dictationError)
    }

    /// Task 728, item 4: discarding the session while a finish is held
    /// cancels the capture too, and the finish writes nothing back.
    func testDiscardWhileFinishingCancelsCapture() async throws {
        let capturing = FakeDictationCapturing()
        let session = makeSession(capturing: capturing)
        session.setDraft("note:")
        let tapToStart = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest(granted: true)
        await tapToStart.value
        let capture = try XCTUnwrap(capturing.captures.first)
        capture.recognize(DictationPiece(text: "buy milk", isFinal: true))
        await waitForDraft(session, "note: buy milk")

        let tapToStop = Task { await session.toggleDictation() }
        await signal(capture.firstFinish)
        session.stopWatching()
        XCTAssertEqual(capture.cancelCount, 1)
        capture.endFirstFinish()
        await tapToStop.value

        XCTAssertEqual(session.dictation.state, .idle)
        XCTAssertEqual(session.draft, "note: buy milk")
        XCTAssertNil(session.dictationError)
    }

    /// Yields until the partials have mirrored `expected` into the draft.
    private func waitForDraft(_ session: ChatSession, _ expected: String) async {
        for _ in 0..<200 where session.draft != expected {
            await Task.yield()
        }
        XCTAssertEqual(session.draft, expected)
    }

    /// Waits for the fake's next signal.
    private func signal(_ stream: AsyncStream<Void>) async {
        for await _ in stream { return }
    }

    /// A chat session that never reaches maxd, with dictation over the fake.
    private func makeSession(capturing: FakeDictationCapturing) -> ChatSession {
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: .ephemeral),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        return ChatSession(
            client: client,
            speaker: MutedSpeaker(),
            cacheStore: nil,
            dictation: Dictation(capturing: capturing),
            lastReached: nil
        )
    }
}

/// Holds the first microphone request until the test answers it; later requests are
/// granted at once and counted. The model is always installed.
@MainActor
private final class FakeDictationCapturing: DictationCapturing {
    private(set) var microphoneRequests = 0
    private(set) var captures: [FakeCaptureSession] = []
    /// Yields once the first microphone request is waiting.
    let firstMicrophoneRequest: AsyncStream<Void>
    private let firstMicrophoneRequestContinuation: AsyncStream<Void>.Continuation
    private var heldAnswer: CheckedContinuation<Bool, Never>?

    init() {
        (firstMicrophoneRequest, firstMicrophoneRequestContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    func answerFirstMicrophoneRequest(granted: Bool) {
        heldAnswer?.resume(returning: granted)
        heldAnswer = nil
    }

    func requestMicrophone() async -> Bool {
        microphoneRequests += 1
        guard microphoneRequests == 1 else { return true }
        return await withCheckedContinuation { continuation in
            heldAnswer = continuation
            firstMicrophoneRequestContinuation.yield()
        }
    }

    func isModelInstalled(locale: Locale) async -> Bool { true }

    func installModel(locale: Locale) async throws {}

    func beginCapture(locale: Locale) async throws -> any DictationCaptureSession {
        let capture = FakeCaptureSession()
        captures.append(capture)
        return capture
    }
}

/// Holds the first finish until the test ends it; later finishes end at once. A finish
/// set to fail throws at once and leaves the pieces open. Every finish and cancel is counted.
@MainActor
private final class FakeCaptureSession: DictationCaptureSession {
    let pieces: AsyncThrowingStream<DictationPiece, any Error>
    private let piecesContinuation: AsyncThrowingStream<DictationPiece, any Error>.Continuation
    private(set) var finishCount = 0
    private(set) var cancelCount = 0
    /// Yields once the first finish is waiting.
    let firstFinish: AsyncStream<Void>
    private let firstFinishContinuation: AsyncStream<Void>.Continuation
    private var heldFinish: CheckedContinuation<Void, Never>?
    private var firstFinishEnded = false
    /// Yields once a finish set to fail is about to throw.
    let finishFailed: AsyncStream<Void>
    private let finishFailedContinuation: AsyncStream<Void>.Continuation
    private var finishFailure: FakeFinishError?

    init() {
        (pieces, piecesContinuation) = AsyncThrowingStream.makeStream(of: DictationPiece.self)
        (firstFinish, firstFinishContinuation) = AsyncStream.makeStream(of: Void.self)
        (finishFailed, finishFailedContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    /// Makes every later finish throw `error` without ending the pieces.
    func failFinish(with error: FakeFinishError) {
        finishFailure = error
    }

    func endPieces() {
        piecesContinuation.finish()
    }

    func recognize(_ piece: DictationPiece) {
        piecesContinuation.yield(piece)
    }

    /// Ends the first finish, or lets it end at once when it has not begun yet.
    func endFirstFinish() {
        firstFinishEnded = true
        heldFinish?.resume()
        heldFinish = nil
    }

    func finish() async throws {
        finishCount += 1
        if let finishFailure {
            finishFailedContinuation.yield()
            throw finishFailure
        }
        if finishCount == 1, !firstFinishEnded {
            await withCheckedContinuation { continuation in
                heldFinish = continuation
                firstFinishContinuation.yield()
            }
        }
        piecesContinuation.finish()
    }

    func cancel() {
        cancelCount += 1
        piecesContinuation.finish()
    }
}

/// The failure a fake finish throws.
private struct FakeFinishError: Error, LocalizedError {
    var errorDescription: String? { "the recognizer could not finalize" }
}

/// Speaks nothing: these tests send nothing.
@MainActor
private final class MutedSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
