import Foundation

/// Editing a sent message and asking for another answer, on `ChatSession`.
///
/// Both cuts are maxd's: the app asks for a revision, then shows the transcript
/// cut the same way (`revising`) and follows the new run. A revision is never
/// replayed by itself, because a retry after an ambiguous failure would cut the
/// reply the first attempt asked for; the chat's next load settles it instead.
extension ChatSession {
    /// Whether the message menu offers edit and ask-again on this message.
    ///
    /// Only while the chat is idle and reachable: maxd refuses a revision of a
    /// chat with a reply in flight, and a message that never reached the engine
    /// has no id to revise. The capability hides the menu on a Mac whose engine
    /// has not updated yet.
    func canRevise(_ message: ChatMessage) -> Bool {
        guard engineHasMessageEdit == true, !isReadOnly, !isLoading, !transcript.isRunning else {
            return false
        }
        return message.runID != nil && !message.needsSendReview && !message.isScheduledEvent
    }

    /// Puts one of the owner's messages in the composer, to be sent as an edit.
    ///
    /// Only an empty composer takes the text: a half-typed message is never
    /// thrown away by opening the menu.
    public func beginEditingMessage(_ id: UUID) {
        guard canMoveToComposer,
            let message = transcript.messages.first(where: { $0.id == id }),
            message.role.isOwner, canRevise(message)
        else { return }
        editingMessageID = id
        restoreDraft(message.text, dictated: false)
        isComposerFocusRequested = true
    }

    /// Whether a message's text may be moved into the composer now:
    /// an empty draft and no attachment chips, since an edit
    /// carries no new files and the chips are never thrown away.
    var canMoveToComposer: Bool {
        draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && pendingAttachments.isEmpty
    }

    /// Gives the composer back without changing the message.
    public func cancelEditingMessage() {
        guard editingMessageID != nil else { return }
        editingMessageID = nil
        restoreDraft("", dictated: false)
    }

    /// Sends the draft as an edit of the message being edited.
    func sendEdit(spoken: Bool, language: String) async {
        guard let id = editingMessageID else { return }
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isReadOnly, let conversationID else { return }
        // The draft this edit owns: if the owner cancels and types a
        // new draft (or edits another message) while maxd answers,
        // the late success must not erase what replaced it (task 720).
        let generation = draftGeneration
        guard let accepted = await revise(conversationID: conversationID, messageID: id, text: text)
        else { return }
        guard !isDiscarded, self.conversationID == conversationID else { return }
        if editingMessageID == id, draftGeneration == generation {
            editingMessageID = nil
            restoreDraft("", dictated: false)
        } else if editingMessageID == id {
            // The edit landed; words typed since are a plain draft now.
            editingMessageID = nil
        }
        if spoken { spokenRuns[accepted.runID] = language }
        startRevisedRun(messageID: id, text: text, runID: accepted.runID)
    }

    /// Asks for another answer to one turn: the owner's message or its reply.
    public func askAgain(messageID: UUID) async {
        guard let conversationID else { return }
        guard let accepted = await revise(conversationID: conversationID, messageID: messageID, text: nil)
        else { return }
        guard !isDiscarded, self.conversationID == conversationID else { return }
        startRevisedRun(messageID: messageID, text: nil, runID: accepted.runID)
    }

    /// Asks maxd for the revision; nil when it failed and the chat says so.
    private func revise(
        conversationID: String, messageID: UUID, text: String?
    ) async -> CreatedRun? {
        do {
            if let text {
                return try await client.editMessage(
                    conversationID: conversationID, messageID: messageID, text: text
                )
            }
            return try await client.regenerateMessage(
                conversationID: conversationID, messageID: messageID
            )
        } catch {
            guard !isDiscarded, self.conversationID == conversationID else { return nil }
            if isConnectionError(error) {
                // The revision may have landed; the next load shows what did.
                await applyConnectionSignal(.unreachable, error: error, saveCache: false)
                return nil
            }
            transcript.failure = ownerFacingErrorText(for: error)
            return nil
        }
    }

    /// Shows the cut transcript and streams the run that answers it.
    private func startRevisedRun(messageID: UUID, text: String?, runID: String) {
        detachReply()
        stopSpeaking()
        transcript = revising(transcript, id: messageID, text: text, runID: runID)
        followQueuedReplies()
        writeCache()
    }
}
