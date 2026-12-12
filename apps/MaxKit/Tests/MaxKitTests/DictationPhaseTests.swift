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
        capturing.answerFirstMicrophoneRequest()
        await firstTap.value

        XCTAssertEqual(capturing.microphoneRequests, 1)
        XCTAssertEqual(capturing.captures.count, 1)
        XCTAssertEqual(capturing.captures.first?.cancelCount, 0)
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
        capturing.answerFirstMicrophoneRequest()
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
        session.isConnected = true
        XCTAssertEqual(session.avatarState, .idle)

        let tapToStart = Task { await session.toggleDictation() }
        await signal(capturing.firstMicrophoneRequest)
        capturing.answerFirstMicrophoneRequest()
        await tapToStart.value
        XCTAssertEqual(session.avatarState, .voiceLive)

        capturing.captures.first?.endFirstFinish()
        await session.toggleDictation()
        XCTAssertEqual(session.avatarState, .idle)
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
            dictation: Dictation(capturing: capturing)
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

    func answerFirstMicrophoneRequest() {
        heldAnswer?.resume(returning: true)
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

/// Holds the first finish until the test ends it; later finishes end at once. Every
/// finish and cancel is counted.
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

    init() {
        (pieces, piecesContinuation) = AsyncThrowingStream.makeStream(of: DictationPiece.self)
        (firstFinish, firstFinishContinuation) = AsyncStream.makeStream(of: Void.self)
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

/// Speaks nothing: these tests send nothing.
@MainActor
private final class MutedSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
