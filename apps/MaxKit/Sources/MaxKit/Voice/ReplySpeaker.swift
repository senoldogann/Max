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

/// Speaks reply sentences with `AVSpeechSynthesizer`, sentence by sentence as
/// they stream in.
///
/// Voice choice: the premium or enhanced voice for the language when one is
/// installed. Otherwise the language's default voice, with a warning logged
/// once per language naming where the better voice is downloaded. The
/// fallback is never silent.
@MainActor
public final class ReplySpeaker: NSObject, ReplySpeaking {
    public private(set) var isSpeaking = false
    public var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    private let synthesizer = AVSpeechSynthesizer()
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "ReplySpeaker")
    /// Utterances handed to the synthesizer and not finished or cancelled yet.
    private var activeUtterances: Set<ObjectIdentifier> = []
    private var voicesByLanguage: [String: AVSpeechSynthesisVoice] = [:]
    private var warnedLanguages: Set<String> = []

    public override init() {
        super.init()
        synthesizer.delegate = self
        #if os(iOS)
        // Dictation leaves the app's audio session in the record category, which
        // cannot play; the synthesizer manages a playback session of its own.
        synthesizer.usesApplicationAudioSession = false
        #endif
    }

    public func enqueue(_ sentence: String, language: String) {
        let text = sentence.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice(for: language)
        activeUtterances.insert(ObjectIdentifier(utterance))
        updateSpeaking()
        synthesizer.speak(utterance)
    }

    public func stop() {
        activeUtterances.removeAll()
        synthesizer.stopSpeaking(at: .immediate)
        updateSpeaking()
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
        updateSpeaking()
    }

    private func updateSpeaking() {
        let speaking = !activeUtterances.isEmpty
        guard speaking != isSpeaking else { return }
        isSpeaking = speaking
        onSpeakingChanged?(speaking)
    }
}

extension ReplySpeaker: AVSpeechSynthesizerDelegate {
    public nonisolated func speechSynthesizer(
        _ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance
    ) {
        let utteranceID = ObjectIdentifier(utterance)
        Task { @MainActor in self.finished(utteranceID) }
    }

    public nonisolated func speechSynthesizer(
        _ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance
    ) {
        let utteranceID = ObjectIdentifier(utterance)
        Task { @MainActor in self.finished(utteranceID) }
    }
}
