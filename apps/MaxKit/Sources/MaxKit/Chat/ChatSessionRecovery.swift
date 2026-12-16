import Foundation

/// Keeping what the owner typed for a chat another device deleted. The
/// text goes back to the composer, and its journal entries stay on disk,
/// marked recovered and never posted, until the owner sends that draft or
/// empties the composer: a killed app, or a reconnect that ends
/// unavailable, finds the text again on the next start.
extension ChatSession {

    /// A post maxd did not accept. Into a chat maxd no longer has, the chat
    /// is left as a deleted one, and this message, still in the queue,
    /// comes back to the composer with the rest of that chat's unsent
    /// text. Otherwise the message, as the live queue holds it now, waits
    /// for review and the draft offers it again; one that left the queue
    /// while its post was unanswered (sent or cleared on a replaced
    /// session) or that is recovered text this session holds is neither
    /// saved nor offered.
    ///
    /// A post that never reached maxd (the connection dropped, or the engine
    /// was stopping) on an engine that keys the message by its id stays in
    /// the queue as it is: the same PUT is safe to repeat, so it goes out
    /// when the connection is back and the owner has nothing to review.
    func postFailed(_ post: PendingChatSend, error: any Error) async {
        // The live session that replaced this one handles the journal entry.
        guard !isDiscarded else { return }
        if post.slash != nil, await handleSlashPostFailure(post, error: error) { return }
        if chatLoadFailure(for: error) == .gone {
            await leaveDeletedChat(id: post.conversationID)
            return
        }
        // An attachment post replays by its stable message id and
        // the same attachment ids, so it is retriable on the same
        // terms as a queued post even without the queue.
        let retriable = (isConnectionError(error) || isEngineStopping(error))
            && (engineHasQueue == true || post.hasAttachments)
        if let live = posts.first(where: { $0.id == post.id }), !isRecovered(live, held: heldRecoveredIDs),
           !retriable
        {
            deferPendingForReview(live)
            // With chips already in the composer, the text is not
            // restored without its files; the entry stays in review.
            if conversationID == live.conversationID, draft.isEmpty,
               !live.hasAttachments || pendingAttachments.isEmpty {
                // The same restore as a manual review, reply target
                // included: an unclear 500 or an undecodable ACK may
                // hide a committed run, and only an exact resend under
                // the same id is answered with that run.
                restoreReviewedPost(live)
            }
        }
        if isConnectionError(error) || isEngineStopping(error) {
            await applyConnectionSignal(.unreachable, error: error, saveCache: false)
        }
    }

    /// Recovers the unsent messages of a deleted chat, the failed one under
    /// review included, into the composer after the draft. Returns whether
    /// the chat had any.
    func recoverUnsentText(of id: String) -> Bool {
        guard let recovery = chatRecovery(
            of: id, posts: posts, held: heldRecoveredIDs, underReview: retryPost, draft: draft
        ) else {
            return false
        }
        markRecovered(recovery.posts)
        if retryPost?.conversationID == id {
            retryPost = nil
        }
        if let text = recovery.text {
            restoreDraft(draftAppending(text, to: draft), dictated: false)
        }
        return true
    }

    /// At a start: recovered entries this session's draft does not hold,
    /// as after the app was killed, go into the composer with the notice.
    /// Returns whether there were any, so the start opens a new chat.
    func recoverUnheldText() -> Bool {
        guard let recovery = unheldRecovery(posts: posts, held: heldRecoveredIDs) else { return false }
        draftRecoveredIDs.formUnion(recovery.posts.map(\.id))
        if let text = recovery.text {
            restoreDraft(draftAppending(text, to: draft), dictated: false)
        }
        notice = .writtenChatDeletedElsewhere
        return true
    }

    /// The owner sent the draft or emptied the composer: the recovered
    /// entries it held leave the journal.
    func acknowledgeRecoveredDraft() {
        for id in draftRecoveredIDs {
            acknowledgePending(id)
        }
        acknowledgedRecoveredIDs.formUnion(draftRecoveredIDs)
        draftRecoveredIDs = []
    }

    /// The recovered entries this session must not recover or post again:
    /// those its draft holds and those handed over and not shown yet.
    var heldRecoveredIDs: Set<UUID> {
        draftRecoveredIDs.union(handedOverRecoveredIDs)
    }

    /// Marks entries recovered, in the journal and in the queue, and notes
    /// that the draft holds them.
    private func markRecovered(_ entries: [PendingChatSend]) {
        for entry in entries {
            var recovered = entry
            recovered.phase = .review
            recovered.recoveredFromDeletedChat = true
            do {
                try pendingStore?.save(recovered)
            } catch {
                chatCacheLogger.warning(
                    "Could not mark a recovered message: \(ownerFacingErrorText(for: error), privacy: .public)"
                )
            }
            updatePending(recovered)
            draftRecoveredIDs.insert(entry.id)
        }
    }
}

/// The entries of one deleted chat to recover, oldest first, and the text
/// they add to the composer; nil text when the draft already has it all.
struct ChatRecovery: Equatable, Sendable {
    let posts: [PendingChatSend]
    let text: String?
}

/// Whether an entry is recovered text for this session: marked so in the
/// journal, or held by the draft, as when the mark could not be saved.
func isRecovered(_ post: PendingChatSend, held: Set<UUID>) -> Bool {
    post.isRecovered || held.contains(post.id)
}

/// What leaving a deleted chat recovers: every unsent message of it not
/// recovered yet. The failed message under review adds its text only when
/// the draft does not hold it already as a whole part between blank lines.
func chatRecovery(
    of conversationID: String, posts: [PendingChatSend], held: Set<UUID>,
    underReview: PendingChatSend?, draft: String
) -> ChatRecovery? {
    let entries = posts
        .filter { $0.conversationID == conversationID && !isRecovered($0, held: held) }
        .sorted { $0.date < $1.date }
    guard !entries.isEmpty else { return nil }
    let texts = entries
        .filter { !($0.id == underReview?.id && draftRemoving([$0.text], from: draft) != draft) }
        .map(\.text)
    return ChatRecovery(posts: entries, text: texts.isEmpty ? nil : texts.joined(separator: "\n\n"))
}

/// The recovered entries the draft does not hold, oldest first.
func unheldRecovery(posts: [PendingChatSend], held: Set<UUID>) -> ChatRecovery? {
    let entries = posts
        .filter { $0.isRecovered && !held.contains($0.id) }
        .sorted { $0.date < $1.date }
    guard !entries.isEmpty else { return nil }
    return ChatRecovery(posts: entries, text: entries.map(\.text).joined(separator: "\n\n"))
}

/// The draft with recovered text after it, a blank line between them.
func draftAppending(_ text: String, to draft: String) -> String {
    draft.isEmpty ? text : draft + "\n\n" + text
}
