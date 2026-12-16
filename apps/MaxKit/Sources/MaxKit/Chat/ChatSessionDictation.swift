import Foundation

/// Dictation on `ChatSession`: push-to-talk into the draft. It never sends.
extension ChatSession {

    /// Starts dictation when idle, or stops it and puts the spoken text in the draft when
    /// recording. A tap while a start or a finish runs does nothing: one dictation at a
    /// time, and the composer shows the mic disabled meanwhile. The draft is never sent
    /// from here, so the owner reads it first.
    public func toggleDictation() async {
        guard !isDiscarded else { return }
        switch dictation.state {
        case .idle: await startDictation()
        case .recording: await finishDictation()
        case .starting, .downloading, .finishing: return
        }
    }

    private func startDictation() async {
        dictationError = nil
        draftBeforeDictation = draft
        dictation.onPartialTranscript = { [weak self] partial in
            guard let self else { return }
            self.setDictatedDraft(
                composerDraft(afterDictation: partial, existingDraft: self.draftBeforeDictation)
            )
        }
        do {
            let locale = try dictationLocale(
                from: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
            try await dictation.start(locale: locale)
            if dictation.state == .recording { haptic(.pushToTalkStarted) }
        } catch is CancellationError {
            // The session was discarded while the start was held; the
            // capture never began and there is no failure to show.
            return
        } catch let error as DictationError {
            dictationError = error
        } catch {
            dictationError = .startFailed(error.localizedDescription)
        }
    }

    private func finishDictation() async {
        let spoken: String
        do {
            spoken = try await dictation.stop()
        } catch is CancellationError {
            // Discarded mid-finish: the draft keeps the words the
            // partials already mirrored.
            return
        } catch {
            // Finalization failed: keep the finalized text as the draft, and show
            // the failure under the composer instead of swallowing it.
            dictationError = (error as? DictationError) ?? .stopFailed(error.localizedDescription)
            spoken = dictation.finalizedTranscript
        }
        setDictatedDraft(composerDraft(afterDictation: spoken, existingDraft: draftBeforeDictation))
        haptic(.pushToTalkEnded)
    }

    /// Records dictated text as the draft. Dictated only while the text differs from what
    /// the owner typed before dictation started.
    private func setDictatedDraft(_ text: String) {
        lastDictatedDraft = text
        draft = text
        draftGeneration += 1
        draftIsDictated = text != draftBeforeDictation
        if draftIsDictated { markRestoredSkillDraftForReview() }
    }
}
