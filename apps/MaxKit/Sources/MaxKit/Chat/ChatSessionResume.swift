import Foundation

/// Resuming a cut-off run from the chat, on `ChatSession` (task 346).
///
/// The engine says which failures may resume (`can_resume` on the
/// message's failure); the button shows only then, and only while the
/// engine lists `run_resume`, the chat is idle and reachable. A resume
/// is never replayed by itself: the engine's once-only claim means a
/// second call after an ambiguous failure answers 409, whose reason
/// the chat shows instead of guessing.
extension ChatSession {
    /// Whether the message's failure offers a Resume button now.
    ///
    /// Offline and read-only hide it: the call could only fail, and
    /// the saved history's caption stays as it is. A reply in flight
    /// hides it too, because the engine refuses a resume while another
    /// run is active in the chat. An engine that does not list
    /// `run_resume` never offers it, so its route is never probed.
    func canResume(_ message: ChatMessage) -> Bool {
        guard engineInfo?.supports(.runResume) == true, !isReadOnly, !isLoading,
            !transcript.isRunning
        else { return false }
        return message.canResumeRun && !message.isScheduledEvent
    }

    /// Asks maxd to resume the cut-off run that answered `messageID`,
    /// then shows the new run as it starts.
    ///
    /// A double tap sends one call: the first tap marks the message
    /// resuming until the call answers. A 409 shows the engine's own
    /// reason under the transcript and keeps the failure caption, so
    /// the owner sees why nothing started. A lost connection may mean
    /// the resume landed anyway; the chat goes read-only and the next
    /// load settles what did, the revision rule.
    public func resumeRun(messageID: UUID) async {
        guard resumingMessageID == nil, let conversationID, let engineInfo,
            let message = transcript.messages.first(where: { $0.id == messageID }),
            canResume(message), let runID = message.runID
        else { return }
        resumingMessageID = messageID
        defer { resumingMessageID = nil }
        let accepted: CreatedRun
        do {
            accepted = try await client.resumeRun(id: runID, engine: engineInfo)
        } catch {
            guard !isDiscarded, self.conversationID == conversationID else { return }
            if isConnectionError(error) {
                await applyConnectionSignal(.unreachable, error: error, saveCache: false)
                return
            }
            transcript.failure = resumeRefusalText(for: error) ?? ownerFacingErrorText(for: error)
            return
        }
        guard !isDiscarded, self.conversationID == conversationID else { return }
        detachReply()
        stopSpeaking()
        transcript = resuming(
            transcript, messageID: messageID, runID: accepted.runID,
            runState: accepted.runState
        )
        followQueuedReplies()
        writeCache()
    }
}
