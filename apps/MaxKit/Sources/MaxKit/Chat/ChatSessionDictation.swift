import Foundation

/// Dictation on `ChatSession`: push-to-talk into the draft. It never sends.
extension ChatSession {

    /// Starts dictation, or stops it and puts the spoken text in the draft. The draft is
    /// never sent from here, so the owner reads it first.
    public func toggleDictation() async {
        if dictation.state == .downloading { return }
        if dictation.state == .recording {
            let spoken: String
            do {
                spoken = try await dictation.stop()
            } catch {
                // Finalization failed: keep the finalized text as the draft, and show
                // the failure under the composer instead of swallowing it.
                dictationError = (error as? DictationError) ?? .stopFailed(error.localizedDescription)
                spoken = dictation.finalizedTranscript
            }
            setDictatedDraft(composerDraft(afterDictation: spoken, existingDraft: draftBeforeDictation))
            return
        }
        dictationError = nil
        draftBeforeDictation = draft
        dictation.onPartialTranscript = { [weak self] partial in
            guard let self else { return }
            self.setDictatedDraft(
                composerDraft(afterDictation: partial, existingDraft: self.draftBeforeDictation)
            )
        }
        do {
            let locale = try dictationLocale(from: storedDictationLocaleIdentifier(defaults: .standard))
            try await dictation.start(locale: locale)
        } catch let error as DictationError {
            dictationError = error
        } catch {
            dictationError = .startFailed(error.localizedDescription)
        }
    }

    /// Records dictated text as the draft. Dictated only while the text differs from what
    /// the owner typed before dictation started.
    private func setDictatedDraft(_ text: String) {
        lastDictatedDraft = text
        draft = text
        draftIsDictated = text != draftBeforeDictation
    }
}
