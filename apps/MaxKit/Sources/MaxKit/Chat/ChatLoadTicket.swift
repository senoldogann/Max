import Foundation

/// Which conversation a chat load's result belongs to, decided when the
/// load starts.
enum ChatLoadScope: Equatable, Sendable {
    /// The load selects a conversation itself, as opening a chat or the
    /// cold start does: only a newer selection makes its result stale.
    case selecting
    /// The load refreshes the conversation that was open when it started
    /// (nil for a new chat with no conversation yet): its result is stale
    /// once a newer selection was made or another conversation is open.
    case continuing(String?)
}

/// One chat load, as the session issued it: the selection it was started
/// under and what its result belongs to.
struct ChatLoadTicket: Equatable, Sendable {
    let generation: UInt64
    let scope: ChatLoadScope
}

/// Whether a load's result may still be applied: no conversation was
/// selected since it started and, for a refresh, the same conversation is
/// still open. A result that may not be applied touches nothing: not the
/// transcript, the flags or the cache.
func chatLoadApplies(
    _ ticket: ChatLoadTicket, currentGeneration: UInt64, openConversationID: String?
) -> Bool {
    guard ticket.generation == currentGeneration else { return false }
    switch ticket.scope {
    case .selecting:
        return true
    case .continuing(let id):
        return openConversationID == id
    }
}

extension ChatSession {
    /// Starts a new selection: every load already in flight becomes stale,
    /// and the returned ticket is the one whose result may apply. The record
    /// of an open chat deleted meanwhile stays: the deleted chat is still
    /// the open one, whichever selection fails. A conversation creation in
    /// flight belongs to the selection that started it: a send in the newer
    /// one starts its own instead of joining a creation whose result is
    /// deleted as an orphan.
    func beginSelection() -> ChatLoadTicket {
        selectionGeneration += 1
        conversationCreation = nil
        invalidateSkillScope()
        selectingConversationID = nil
        return ChatLoadTicket(generation: selectionGeneration, scope: .selecting)
    }

    /// A ticket for a load that refreshes the conversation open now.
    func continuingTicket() -> ChatLoadTicket {
        continuingTicket(for: conversationID)
    }

    /// A ticket for work that belongs to one conversation, open now or
    /// not: a queued send posting into its chat, a reply followed in it,
    /// an approval switch for it. Its result applies only while no newer
    /// selection was made and that conversation is the open one, the same
    /// rule a refresh load follows (task 356).
    func continuingTicket(for id: String?) -> ChatLoadTicket {
        ChatLoadTicket(generation: selectionGeneration, scope: .continuing(id))
    }

    /// Whether this load's result may still be applied: never on a
    /// discarded session.
    func applies(_ ticket: ChatLoadTicket) -> Bool {
        !isDiscarded && chatLoadApplies(
            ticket, currentGeneration: selectionGeneration, openConversationID: conversationID
        )
    }

    /// Ends the spinner for a selection's load, only while that selection is
    /// still the latest: an older load that ends first leaves it on.
    func endLoading(_ ticket: ChatLoadTicket) {
        if ticket.generation == selectionGeneration {
            isLoading = false
            selectingConversationID = nil
            deletedWhileSelecting = nil
        }
    }

    /// Logs a load whose result is dropped because another conversation was
    /// selected meanwhile; a failure keeps its words in the log, never on
    /// the chat open now.
    func dropStaleLoad(_ load: String, failure: (any Error)?) {
        if let failure {
            chatCacheLogger.notice(
                "Dropped a stale \(load, privacy: .public) that failed: \(ownerFacingErrorText(for: failure), privacy: .public)"
            )
        } else {
            chatCacheLogger.notice("Dropped a stale \(load, privacy: .public)")
        }
    }
}
