import AVFoundation
import Foundation
import os

/// Where spoken reply sentences go. `ChatSession` talks to this protocol so
/// its tests can record the sentences instead of hearing them.
@MainActor
public protocol ReplySpeaking: AnyObject {
    /// Whether a sentence is being spoken or waiting to be spoken.
    var isSpeaking: Bool { get }
    /// Called on every change of `isSpeaking`, for the avatar.
    var onSpeakingChanged: (@MainActor (Bool) -> Void)? { get set }
    /// Queues one sentence in the given language, such as "tr-TR".
    func enqueue(_ sentence: String, language: String)
    /// Stops speaking now and drops every queued sentence.
    func stop()
}

/// The synthesizer `ReplySpeaker` drives, so its tests can record the
/// utterances instead of hearing them.
@MainActor
protocol ReplySynthesizing: AnyObject {
    /// An utterance finished or was cancelled, by identity.
    var onUtteranceFinished: (@MainActor (ObjectIdentifier) -> Void)? { get set }
    func speak(_ utterance: AVSpeechUtterance)
    func stopSpeaking()
    /// Holds the current utterance where it is, for barge-in ducking.
    func pauseSpeaking()
    func continueSpeaking()
}

/// Speaks reply sentences with `AVSpeechSynthesizer`, sentence by sentence as
/// they stream in.
///
/// Voice choice: the premium or enhanced voice for the language when one is
/// installed. Otherwise the language's default voice, with a warning logged
/// once per language naming where the better voice is downloaded. The
/// fallback is never silent.
///
/// On iOS the first sentence takes the app's audio session over as
/// playback (`.playback` / `.spokenAudio`) before it speaks: dictation
/// leaves the shared session in the record category, which cannot play,
/// and the default category is muted by the silent switch, while the
/// owner explicitly asked to hear the reply. The session is handed back
/// when speaking ends or stops. An interruption or a lost output route
/// stops the speech and drops what was queued; nothing resumes on its
/// own, and sentences arriving while either holds are dropped. The two
/// causes are tracked separately, so one clearing never releases the
/// other.
@MainActor
public final class ReplySpeaker: NSObject, ReplySpeaking {
    public private(set) var isSpeaking = false
    public var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    private let synthesizer: any ReplySynthesizing
    private let audioSession: any ReplyAudioSessionControlling
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "ReplySpeaker")
    /// Utterances handed to the synthesizer and not finished or cancelled yet.
    private var activeUtterances: Set<ObjectIdentifier> = []
    private var voicesByLanguage: [String: AVSpeechSynthesisVoice] = [:]
    private var warnedLanguages: Set<String> = []
    /// Whether this speaker holds the playback audio session.
    private var holdsAudioSession = false
    /// Why speech is held back. An interruption and a lost route each
    /// stop it, and sentences arriving while either holds are dropped,
    /// not queued; one clearing does not release the other.
    private enum HoldCause {
        case interruption
        case routeLost
    }
    private var holdCauses: Set<HoldCause> = []
    private var isHeldBack: Bool { !holdCauses.isEmpty }
    /// Paused for a barge-in candidate (task 618 slice 2b). The
    /// synthesizer has no gain to duck with, so ducking holds the
    /// utterance where it is; a confirmed onset stops it for good
    /// through `stop()`, a false candidate resumes it with `unduck()`.
    private var isDucked = false

    public override convenience init() {
        self.init(
            synthesizer: SystemReplySynthesizer(), audioSession: SystemReplyAudioSession())
    }

    init(synthesizer: any ReplySynthesizing, audioSession: any ReplyAudioSessionControlling) {
        self.synthesizer = synthesizer
        self.audioSession = audioSession
        super.init()
        synthesizer.onUtteranceFinished = { [weak self] utteranceID in
            self?.finished(utteranceID)
        }
        audioSession.onInterruptionBegan = { [weak self] in
            self?.holdBack(.interruption)
        }
        audioSession.onInterruptionEnded = { [weak self] in
            self?.holdCauses.remove(.interruption)
        }
        audioSession.onRouteLost = { [weak self] in
            self?.holdBack(.routeLost)
        }
        audioSession.onRouteAvailable = { [weak self] in
            self?.holdCauses.remove(.routeLost)
        }
    }

    public func enqueue(_ sentence: String, language: String) {
        let text = sentence.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isHeldBack else { return }
        if activeUtterances.isEmpty {
            activateAudioSession()
        }
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice(for: language)
        activeUtterances.insert(ObjectIdentifier(utterance))
        updateSpeaking()
        synthesizer.speak(utterance)
    }

    /// Ducks for a barge-in candidate: the voice holds within the
    /// endpointer's 250 ms budget while the onset is confirmed.
    public func duck() {
        guard isSpeaking, !isDucked else { return }
        isDucked = true
        synthesizer.pauseSpeaking()
    }

    /// The candidate was a cough or a door: the voice resumes where
    /// it held, queue intact.
    public func unduck() {
        guard isDucked else { return }
        isDucked = false
        synthesizer.continueSpeaking()
    }

    public func stop() {
        // An explicit stop (a new reply, leaving the chat) also releases
        // every hold-back, so the next reply can speak.
        holdCauses.removeAll()
        stopSpeaking()
    }

    /// An interruption or a lost route: stop now, drop the queue, and
    /// hold back sentences that arrive until that cause clears.
    private func holdBack(_ cause: HoldCause) {
        holdCauses.insert(cause)
        stopSpeaking()
    }

    private func stopSpeaking() {
        isDucked = false
        activeUtterances.removeAll()
        synthesizer.stopSpeaking()
        releaseAudioSession()
        updateSpeaking()
    }

    /// Takes the audio session over as playback before the first
    /// sentence. A failure is logged and speaking still tries: the
    /// synthesizer may yet be heard, and silence must not be silent.
    private func activateAudioSession() {
        guard !holdsAudioSession else { return }
        do {
            try audioSession.activatePlayback()
            holdsAudioSession = true
        } catch {
            logger.error(
                "Could not activate the playback audio session: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    private func releaseAudioSession() {
        guard holdsAudioSession else { return }
        holdsAudioSession = false
        audioSession.deactivatePlayback()
    }

    /// The best installed voice for the language: premium over enhanced over
    /// default, an exact language match over the same primary language.
    private func voice(for language: String) -> AVSpeechSynthesisVoice? {
        if let cached = voicesByLanguage[language] {
            return cached
        }
        let primary = language.split(separator: "-").first.map(String.init) ?? language
        let candidates = AVSpeechSynthesisVoice.speechVoices().filter { voice in
            voice.language == language || voice.language.hasPrefix(primary + "-")
        }
        let best = candidates.max { left, right in
            (left.language == language ? 1 : 0, left.quality.rawValue)
                < (right.language == language ? 1 : 0, right.quality.rawValue)
        }
        let chosen = best ?? AVSpeechSynthesisVoice(language: language)
        if best == nil || best?.quality == .default {
            warnAboutDefaultVoice(language: language)
        }
        voicesByLanguage[language] = chosen
        return chosen
    }

    private func warnAboutDefaultVoice(language: String) {
        guard warnedLanguages.insert(language).inserted else { return }
        logger.warning(
            """
            No enhanced or premium voice for \(language, privacy: .public); \
            speaking with the default voice. Download the enhanced voice in \
            System Settings → Accessibility → Spoken Content.
            """
        )
    }

    private func finished(_ utteranceID: ObjectIdentifier) {
        activeUtterances.remove(utteranceID)
        if activeUtterances.isEmpty {
            releaseAudioSession()
        }
        updateSpeaking()
    }

    private func updateSpeaking() {
        let speaking = !activeUtterances.isEmpty
        guard speaking != isSpeaking else { return }
        isSpeaking = speaking
        onSpeakingChanged?(speaking)
    }
}

/// The live synthesizer. It uses the application's audio session, which
/// `ReplySpeaker` sets to playback before the first sentence; letting the
/// synthesizer manage its own session left the reply muted by the silent
/// switch after dictation.
@MainActor
final class SystemReplySynthesizer: NSObject, ReplySynthesizing {
    var onUtteranceFinished: (@MainActor (ObjectIdentifier) -> Void)?

    private let synthesizer = AVSpeechSynthesizer()

    override init() {
        super.init()
        synthesizer.delegate = self
        #if os(iOS)
            synthesizer.usesApplicationAudioSession = true
        #endif
    }

    func speak(_ utterance: AVSpeechUtterance) {
        synthesizer.speak(utterance)
    }

    func stopSpeaking() {
        synthesizer.stopSpeaking(at: .immediate)
    }

    func pauseSpeaking() {
        synthesizer.pauseSpeaking(at: .immediate)
    }

    func continueSpeaking() {
        synthesizer.continueSpeaking()
    }
}

extension SystemReplySynthesizer: AVSpeechSynthesizerDelegate {
    nonisolated func speechSynthesizer(
        _ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance
    ) {
        let utteranceID = ObjectIdentifier(utterance)
        Task { @MainActor in self.onUtteranceFinished?(utteranceID) }
    }

    nonisolated func speechSynthesizer(
        _ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance
    ) {
        let utteranceID = ObjectIdentifier(utterance)
        Task { @MainActor in self.onUtteranceFinished?(utteranceID) }
    }
}
