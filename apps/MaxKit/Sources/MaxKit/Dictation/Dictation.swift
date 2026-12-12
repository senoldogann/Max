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

/// Where dictation stands. The composer reads it to keep the mic control while recording.
public enum DictationState: Equatable, Sendable {
    case idle
    case downloading
    case recording
}

/// On-device dictation over the Speech framework's `SpeechAnalyzer` API with a
/// `DictationTranscriber` module: the same models as system dictation, never a server
/// recognizer. Push-to-talk: `start(locale:)` begins recording, `stop()` ends it and
/// returns the final transcript.
///
/// A thin adapter: the transcript math lives in the pure functions above, and the
/// microphone and recognizer behind `DictationCapturing`.
@MainActor
@Observable
public final class Dictation {
    public private(set) var state = DictationState.idle
    /// Finalized text plus the current volatile tail, updated as results arrive.
    public private(set) var partialTranscript = ""
    /// Runs on every partial transcript, so the chat can mirror it into the draft.
    var onPartialTranscript: (@MainActor (String) -> Void)?

    private var finalizedText = ""
    private var volatileText = ""
    private var capture: (any DictationCaptureSession)?
    private var resultsTask: Task<Void, Never>?
    private let capturing: any DictationCapturing
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "Dictation")

    /// Dictation over the microphone and the on-device Speech models.
    public convenience init() {
        self.init(capturing: SpeechDictationCapturing())
    }

    init(capturing: any DictationCapturing) {
        self.capturing = capturing
    }

    /// The finalized text so far, for the composer to keep when finalization fails.
    public var finalizedTranscript: String {
        finalizedText.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Asks for microphone permission at first use, downloads the locale's
    /// on-device model when it is not installed, then starts recording.
    public func start(locale: Locale) async throws {
        guard state == .idle else { return }
        do {
            guard await capturing.requestMicrophone() else { throw DictationError.microphoneDenied }
            try await installModel(locale: locale)
            try await beginAnalysis(locale: locale)
            state = .recording
        } catch is CancellationError {
            abandonCapture()
            state = .idle
            throw CancellationError()
        } catch {
            abandonCapture()
            state = .idle
            throw (error as? DictationError) ?? DictationError.startFailed(error.localizedDescription)
        }
    }

    /// Stops recording and returns the final transcript, without sending anything.
    /// Throws when finalization fails, so the composer can show the failure; the
    /// finalized text is still available as `finalizedTranscript`.
    public func stop() async throws -> String {
        guard state == .recording else { return "" }
        var finalizationError: Error?
        do {
            try await capture?.finish()
        } catch {
            finalizationError = error
            logger.error("Dictation finalization failed: \(error, privacy: .public)")
        }
        await resultsTask?.value
        resultsTask = nil
        capture = nil
        state = .idle
        if let finalizationError {
            throw DictationError.stopFailed(finalizationError.localizedDescription)
        }
        return finalizedTranscript
    }

    /// Starts the locale's model download when it is not installed, and reports the
    /// downloading state while it runs.
    private func installModel(locale: Locale) async throws {
        guard !(await capturing.isModelInstalled(locale: locale)) else { return }
        state = .downloading
        try await capturing.installModel(locale: locale)
    }

    private func beginAnalysis(locale: Locale) async throws {
        let capture = try await capturing.beginCapture(locale: locale)
        self.capture = capture
        finalizedText = ""
        volatileText = ""
        partialTranscript = ""
        resultsTask = Task { [weak self] in
            await self?.collectResults(from: capture)
        }
    }

    /// Folds results into the partial transcript: a final result is kept once, a volatile
    /// result replaces the tail until its final arrives.
    private func collectResults(from capture: any DictationCaptureSession) async {
        do {
            for try await piece in capture.pieces {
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

    /// Stops a half-started session: cancels the running tasks and releases the capture.
    private func abandonCapture() {
        resultsTask?.cancel()
        resultsTask = nil
        capture?.cancel()
        capture = nil
    }
}
