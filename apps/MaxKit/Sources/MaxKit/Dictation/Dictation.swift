import Foundation
import Observation
import os

/// The UserDefaults key for the dictation language, shared by the Mac settings picker and the chat.
public let dictationLocaleDefaultsKey = "dictationLocale"

/// The stored dictation language, or Turkish when nothing is stored yet.
public func storedDictationLocaleIdentifier(defaults: UserDefaults) -> String {
    defaults.string(forKey: dictationLocaleDefaultsKey) ?? "tr-TR"
}

/// A stored dictation setting that names no supported language.
public enum DictationLocaleError: Error, Equatable {
    case unsupported(String)
}

/// The supported locale a stored setting string names. Anything else throws, so an unknown
/// stored value never silently becomes another language.
public func dictationLocale(from stored: String) throws -> Locale {
    switch stored {
    case "tr-TR": return Locale(identifier: "tr-TR")
    case "en-US": return Locale(identifier: "en-US")
    default: throw DictationLocaleError.unsupported(stored)
    }
}

/// The draft after dictation adds `transcript` to `existingDraft`: the two parts joined with
/// one space, with surrounding whitespace trimmed. Either part may be empty.
public func composerDraft(afterDictation transcript: String, existingDraft: String) -> String {
    let spoken = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
    let typed = existingDraft.trimmingCharacters(in: .whitespacesAndNewlines)
    switch (typed.isEmpty, spoken.isEmpty) {
    case (true, true): return ""
    case (true, false): return spoken
    case (false, true): return typed
    case (false, false): return typed + " " + spoken
    }
}

/// Why dictation could not start, stop, or download its model. The UI shows the
/// description, so it names the fix. The `String` cases carry the underlying error's
/// description, so the cause is never lost.
public enum DictationError: Error, Equatable {
    case microphoneDenied
    case microphoneUnavailable
    case modelDownloadFailed(String)
    case startFailed(String)
    case stopFailed(String)
    case noAudioFormat
}

extension DictationError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .microphoneDenied:
            return String(localized: "Max needs the microphone. Turn it on in System Settings → Privacy & Security → Microphone.", bundle: .module)
        case .microphoneUnavailable:
            return String(localized: "Max could not find a microphone on this device.", bundle: .module)
        case .modelDownloadFailed(let cause):
            return String(localized: "Max could not download the dictation model. Check the connection and try again. \(cause)", bundle: .module)
        case .startFailed(let cause):
            return String(localized: "Max could not start dictation. \(cause)", bundle: .module)
        case .stopFailed(let cause):
            return String(localized: "Max could not finish dictation. \(cause)", bundle: .module)
        case .noAudioFormat:
            return String(localized: "Max could not find an audio format for this dictation model.", bundle: .module)
        }
    }
}

/// On-device dictation over the Speech framework's `SpeechAnalyzer` API with a
/// `DictationTranscriber` module: the same models as system dictation, never a server
/// recognizer. Push-to-talk: `start(locale:)` begins recording, `stop()` ends it and
/// returns the final transcript.
///
/// One dictation at a time: `phase` is the only state, and `start` and `stop` are the
/// only places that move it. `start` claims the phase before its first suspension and
/// `stop` before its first, so a second call while either runs does nothing. The
/// transcript math lives in the pure functions above; the microphone and the recognizer
/// sit behind `DictationCapturing`.
@MainActor
@Observable
public final class Dictation {
    private var phase = DictationPhase.idle
    /// Finalized text plus the current volatile tail, updated as results arrive.
    public private(set) var partialTranscript = ""
    /// Runs on every partial transcript, so the chat can mirror it into the draft.
    var onPartialTranscript: (@MainActor (String) -> Void)?

    private var finalizedText = ""
    private var volatileText = ""
    private let capturing: any DictationCapturing
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "Dictation")

    /// Dictation over the microphone and the on-device Speech models.
    public convenience init() {
        self.init(capturing: SpeechDictationCapturing())
    }

    init(capturing: any DictationCapturing) {
        self.capturing = capturing
    }

    public var state: DictationState { dictationState(of: phase) }

    /// The finalized text so far, for the composer to keep when finalization fails.
    public var finalizedTranscript: String {
        finalizedText.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Asks for microphone permission at first use, downloads the locale's on-device
    /// model when it is not installed, then starts recording. Does nothing unless idle.
    public func start(locale: Locale) async throws {
        guard case .idle = phase else { return }
        let id = UUID()
        phase = .starting(id)
        do {
            guard await capturing.requestMicrophone() else { throw DictationError.microphoneDenied }
            try await installModel(locale: locale, id: id)
            let session = try await capturing.beginCapture(locale: locale)
            adopt(session, id: id)
        } catch {
            if startingDictationID(of: phase) == id { phase = .idle }
            if error is CancellationError { throw error }
            throw (error as? DictationError) ?? DictationError.startFailed(error.localizedDescription)
        }
    }

    /// Stops recording and returns the final transcript, without sending anything.
    /// Does nothing unless recording. Throws when finalization fails, so the composer
    /// can show the failure; the finalized text is still available as `finalizedTranscript`.
    public func stop() async throws -> String {
        guard case .recording(let capture) = phase else { return "" }
        phase = .finishing(capture.id)
        var finalizationError: Error?
        do {
            try await capture.session.finish()
        } catch {
            finalizationError = error
            logger.error("Dictation finalization failed: \(error, privacy: .public)")
        }
        await capture.resultsTask.value
        phase = .idle
        if let finalizationError {
            throw DictationError.stopFailed(finalizationError.localizedDescription)
        }
        return finalizedTranscript
    }

    /// Starts the locale's model download when it is not installed, and reports the
    /// downloading state while it runs.
    private func installModel(locale: Locale, id: UUID) async throws {
        guard !(await capturing.isModelInstalled(locale: locale)) else { return }
        if startingDictationID(of: phase) == id { phase = .downloading(id) }
        try await capturing.installModel(locale: locale)
    }

    /// Makes the started capture the recording, when the start still owns the phase;
    /// otherwise the capture is released, so it never outlives its dictation.
    private func adopt(_ session: any DictationCaptureSession, id: UUID) {
        guard startingDictationID(of: phase) == id else {
            session.cancel()
            return
        }
        finalizedText = ""
        volatileText = ""
        partialTranscript = ""
        let resultsTask = Task { [weak self] in
            guard let self else { return }
            await self.collectResults(from: session, id: id)
        }
        phase = .recording(DictationCapture(id: id, session: session, resultsTask: resultsTask))
    }

    /// Folds results into the partial transcript while the capture is this dictation's:
    /// a final result is kept once, a volatile result replaces the tail until its final arrives.
    private func collectResults(from session: any DictationCaptureSession, id: UUID) async {
        do {
            for try await piece in session.pieces {
                guard capturingDictationID(of: phase) == id else { return }
                if piece.isFinal {
                    finalizedText = composerDraft(afterDictation: piece.text, existingDraft: finalizedText)
                    volatileText = ""
                } else {
                    volatileText = piece.text
                }
                partialTranscript = composerDraft(afterDictation: volatileText, existingDraft: finalizedText)
                onPartialTranscript?(partialTranscript)
            }
        } catch {
            // The results stream ends with the analysis; a failure here leaves the
            // finalized text as the transcript, and the error is logged, not swallowed.
            logger.error("Dictation results stream failed: \(error, privacy: .public)")
        }
    }
}
