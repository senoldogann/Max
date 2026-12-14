import AVFoundation
import Foundation
import Speech

/// The live capture over the Speech framework: the microphone permission, the on-device
/// model through `DictationModel`, and a `SpeechAnalyzer` with a `DictationTranscriber`
/// module fed by `DictationAudioFeed`.
@MainActor
struct SpeechDictationCapturing: DictationCapturing {

    /// Asks for the microphone only. The on-device `DictationTranscriber` needs no speech
    /// recognition authorization (checked on macOS 26), and that system prompt would wrongly
    /// tell the owner that speech is sent to Apple.
    func requestMicrophone() async -> Bool {
        await AVCaptureDevice.requestAccess(for: .audio)
    }

    func isModelInstalled(locale: Locale) async -> Bool {
        await DictationModel.isInstalled(locale: locale)
    }

    func installModel(locale: Locale) async throws {
        try await DictationModel.install(locale: locale)
    }

    func beginCapture(locale: Locale) async throws -> any DictationCaptureSession {
        let transcriber = DictationTranscriber(locale: locale, preset: .progressiveLongDictation)
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw DictationError.noAudioFormat
        }
        let feed = DictationAudioFeed()
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let input: AsyncStream<AnalyzerInput>
        do {
            input = try feed.start(format: format)
        } catch let error as DictationAudioFeedError {
            throw DictationError.startFailed(error.localizedDescription)
        } catch {
            throw DictationError.microphoneUnavailable
        }
        return SpeechDictationCaptureSession(feed: feed, analyzer: analyzer, transcriber: transcriber, input: input)
    }
}

/// The recognizer a capture ends when it is cancelled (task 498). The protocol exists so a
/// test can count that ending without a microphone; `SpeechAnalyzer` is the only live one.
protocol SpeechAnalyzerEnding: Sendable {
    /// Finalizes what it has and stops, ending the analyzer's own tasks.
    func endNow() async
}

extension SpeechAnalyzer: SpeechAnalyzerEnding {
    func endNow() async {
        await cancelAndFinishNow()
    }
}

/// Ends a cancelled capture's analyzer on its own task: `cancel()` cannot await, and
/// cancelling the analysis and results tasks does not end the analyzer.
@MainActor
func endAnalyzerAfterCancel(_ analyzer: any SpeechAnalyzerEnding) {
    Task { await analyzer.endNow() }
}

/// One live capture: the feed's engine runs, the analyzer reads its stream, and the
/// transcriber's results become `pieces`.
@MainActor
final class SpeechDictationCaptureSession: DictationCaptureSession {
    let pieces: AsyncThrowingStream<DictationPiece, any Error>
    private let feed: DictationAudioFeed
    private let analyzer: SpeechAnalyzer
    private let analysisTask: Task<CMTime?, any Error>
    private let resultsTask: Task<Void, Never>
    private let piecesContinuation: AsyncThrowingStream<DictationPiece, any Error>.Continuation

    init(
        feed: DictationAudioFeed,
        analyzer: SpeechAnalyzer,
        transcriber: DictationTranscriber,
        input: AsyncStream<AnalyzerInput>
    ) {
        let (pieces, continuation) = AsyncThrowingStream.makeStream(of: DictationPiece.self)
        self.pieces = pieces
        piecesContinuation = continuation
        self.feed = feed
        self.analyzer = analyzer
        resultsTask = Task {
            do {
                for try await result in transcriber.results {
                    continuation.yield(DictationPiece(text: String(result.text.characters), isFinal: result.isFinal))
                }
                continuation.finish()
            } catch {
                continuation.finish(throwing: error)
            }
        }
        analysisTask = Task {
            try await analyzer.analyzeSequence(input)
        }
    }

    /// Ends the input stream, then finalizes through the last analyzed time, or cancels
    /// when nothing was analyzed. `AVAudioConverter` holds no flushable tail.
    func finish() async throws {
        feed.stop()
        if let lastTime = try await analysisTask.value {
            try await analyzer.finalizeAndFinish(through: lastTime)
        } else {
            await analyzer.cancelAndFinishNow()
        }
    }

    /// Stops the microphone and the analysis, and ends `pieces` here rather than waiting
    /// for the transcriber's results to notice the cancellation. Cancelling the two tasks
    /// does not end the analyzer: a `finish()` that threw can leave it, and its transcriber,
    /// running after the dictation looks idle (task 498). So the analyzer is ended here too,
    /// once the microphone is stopped, on its own task because this call cannot await.
    func cancel() {
        analysisTask.cancel()
        resultsTask.cancel()
        feed.stop()
        piecesContinuation.finish()
        endAnalyzerAfterCancel(analyzer)
    }
}
