import Foundation

/// Message draft card actions (task 866): the card tap is the approval for
/// Send; Edit and Discard only change the draft. All three are guarded by the
/// engine's `message_drafts` feature and never touch the composer.
extension ChatSession {
    func performMessageDraft(
        _ card: MessageDraftCard, action: MessageDraftAction
    ) async throws -> MessageDraftOut {
        guard let engine = engineInfo else {
            throw EngineCapabilityMissing(capability: EngineFeature.messageDrafts.rawValue)
        }
        switch action {
        case .load:
            return try await client.messageDraft(id: card.id, engine: engine)
        case .send(let revision):
            return try await client.sendMessageDraft(
                id: card.id, revision: revision, engine: engine
            )
        case .edit(let text):
            return try await client.editMessageDraft(id: card.id, text: text, engine: engine)
        case .discard:
            return try await client.discardMessageDraft(id: card.id, engine: engine)
        }
    }
}
