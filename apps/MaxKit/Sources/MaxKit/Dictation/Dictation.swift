import Foundation
import Observation
import os

/// The UserDefaults key for the dictation language, shared by the Mac settings picker and the chat.
public let dictationLocaleDefaultsKey = "dictationLocale"

/// The stored dictation language, or `fallback` — the app's own language — when this
/// device has not picked one yet.
public func storedDictationLocaleIdentifier(defaults: UserDefaults, fallback: String) -> String {
    defaults.string(forKey: dictationLocaleDefaultsKey) ?? fallback
}

/// The dictation language a device uses now: the stored one, or the app's own language.
/// A per-device setting, read from that device's defaults and interface language.
public func currentDictationLocaleIdentifier(defaults: UserDefaults, bundle: Bundle) -> String {
    storedDictationLocaleIdentifier(
        defaults: defaults,
        fallback: defaultDictationLocaleIdentifier(appLanguage: appInterfaceLocale(bundle: bundle))
    )
}

/// The dictation language a device uses until the owner picks one: the app's own interface
/// language, so an interface in English does not dictate in Turkish.
///
/// Max ships English and Turkish. Any other interface language gets English, which is also
/// the language the bundle falls back to.
public func defaultDictationLocaleIdentifier(appLanguage: Locale) -> String {
    switch appLanguage.language.languageCode?.identifier {
    case "tr": return "tr-TR"
    default: return "en-US"
    }
}

/// A stored dictation setting that names no supported language.
public enum DictationLocaleError: Error, Equatable {
    case unsupported(String)
}

/// The locale a stored setting names. Anything but a full BCP 47 locale — no language, no
/// region, or an underscore form — throws, so a stray stored value never silently becomes
/// another language. Which locales a device can dictate in is the Speech framework's list,
/// which the picker shows.
public func dictationLocale(from stored: String) throws -> Locale {
    let locale = Locale(identifier: stored)
    guard locale.identifier(.bcp47) == stored,
        locale.language.languageCode != nil,
        locale.region != nil
    else { throw DictationLocaleError.unsupported(stored) }
    return locale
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
            #if os(iOS)
            return String(localized: "Max needs the microphone. Turn it on in Settings → Max → Microphone.", table: "Dictation", bundle: .module)
            #else
            return String(localized: "Max needs the microphone. Turn it on in System Settings → Privacy & Security → Microphone.", table: "Dictation", bundle: .module)
            #endif
        case .microphoneUnavailable:
            return String(localized: "Max could not find a microphone on this device.", table: "Dictation", bundle: .module)
        case .modelDownloadFailed(let cause):
            return String(localized: "Max could not download the dictation model. Check the connection and try again. \(cause)", table: "Dictation", bundle: .module)
        case .startFailed(let cause):
            return String(localized: "Max could not start dictation. \(cause)", table: "Dictation", bundle: .module)
        case .stopFailed(let cause):
            return String(localized: "Max could not finish dictation. \(cause)", table: "Dictation", bundle: .module)
        case .noAudioFormat:
            return String(localized: "Max could not find an audio format for this dictation model.", table: "Dictation", bundle: .module)
        }
    }
}

/// On-device dictation over the Speech framework's `SpeechAnalyzer` API with a
/// `DictationTranscriber` module: the same models as system dictation, never a server
/// recognizer. Push-to-talk: `start(locale:)` begins recording, `stop()` ends it and
/// returns the final transcript.
///
/// One dictation at a time: `phase` is the only state, and only `start`, `stop` and
/// `cancel` move it. `start` runs only from idle and claims the phase before its first
/// suspension; `stop` runs only from recording and claims it before its first. So while
/// either runs, a second call does nothing; a `cancel` in flight makes the running call
/// abandon at its next await instead of writing the phase. The transcript math
/// lives in the pure functions above; the microphone and the recognizer sit behind
/// `DictationCapturing`.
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
    /// Bumped by `cancel()`: a start or finish still in flight from before
    /// the cancel sees a stale generation when its await returns and
    /// abandons instead of adopting a capture or writing the phase.
    private var generation = 0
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
        phase = .starting
        let startGeneration = generation
        do {
            guard await capturing.requestMicrophone() else { throw DictationError.microphoneDenied }
            try checkNotCancelled(startGeneration)
            try await installModel(locale: locale, generation: startGeneration)
            let session = try await capturing.beginCapture(locale: locale)
            guard startGeneration == generation else {
                // Cancelled while the microphone was starting: the capture
                // that just began stops again instead of recording into a
                // session nobody owns (task 728).
                session.cancel()
                throw CancellationError()
            }
            adopt(session)
        } catch {
            if startGeneration == generation { phase = .idle }
            if error is CancellationError { throw error }
            throw (error as? DictationError) ?? DictationError.startFailed(error.localizedDescription)
        }
    }

    /// Stops dictation at once, whatever phase it is in: a recording's
    /// capture is cancelled, and a start or finish still in flight
    /// abandons when its await returns. The transcript so far stays, so
    /// the draft the partials already mirrored keeps its words. The chat
    /// session calls this when it is discarded, so a replaced session
    /// never keeps the microphone (task 728).
    public func cancel() {
        generation += 1
        onPartialTranscript = nil
        switch phase {
        case .recording(let capture), .finishing(let capture):
            capture.session.cancel()
            capture.resultsTask.cancel()
        case .idle, .starting, .downloading:
            break
        }
        phase = .idle
    }

    /// Throws `CancellationError` when `cancel()` ran since `generation`.
    private func checkNotCancelled(_ startGeneration: Int) throws {
        guard startGeneration == generation else { throw CancellationError() }
    }

    /// Stops recording and returns the final transcript, without sending anything.
    /// Does nothing unless recording. Throws when finalization fails, so the composer
    /// can show the failure; the finalized text is still available as `finalizedTranscript`.
    /// A failed finalization cancels the capture, so its pieces end and the phase returns
    /// to idle even when the recognizer would never end them.
    public func stop() async throws -> String {
        guard case .recording(let capture) = phase else { return "" }
        phase = .finishing(capture)
        let stopGeneration = generation
        var finalizationError: Error?
        do {
            try await capture.session.finish()
        } catch {
            finalizationError = error
            capture.session.cancel()
            logger.error("Dictation finalization failed: \(error, privacy: .public)")
        }
        await capture.resultsTask.value
        // Cancelled mid-finish: the phase is already idle and the draft
        // keeps the words the partials mirrored, so nothing is written
        // back here.
        try checkNotCancelled(stopGeneration)
        phase = .idle
        if let finalizationError {
            throw DictationError.stopFailed(finalizationError.localizedDescription)
        }
        return finalizedTranscript
    }

    /// Starts the locale's model download when it is not installed, and reports the
    /// downloading state while it runs.
    private func installModel(locale: Locale, generation startGeneration: Int) async throws {
        guard !(await capturing.isModelInstalled(locale: locale)) else { return }
        try checkNotCancelled(startGeneration)
        phase = .downloading
        try await capturing.installModel(locale: locale)
        try checkNotCancelled(startGeneration)
    }

    /// Makes the started capture the recording, with a fresh transcript.
    private func adopt(_ session: any DictationCaptureSession) {
        finalizedText = ""
        volatileText = ""
        partialTranscript = ""
        let resultsTask = Task { [weak self] in
            guard let self else { return }
            await self.collectResults(from: session)
        }
        phase = .recording(DictationCapture(session: session, resultsTask: resultsTask))
    }

    /// Folds results into the partial transcript: a final result is kept once, a volatile
    /// result replaces the tail until its final arrives.
    private func collectResults(from session: any DictationCaptureSession) async {
        do {
            for try await piece in session.pieces {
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
