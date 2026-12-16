import Foundation

/// Posting one queued entry (task 698 split this out of
/// `ChatSessionQueue.swift` for the 400-line rule).
extension ChatSession {
    /// The entry's source, only for an engine whose version answer
    /// reports `message_source`: an older engine refuses the field
    /// (task 691), so the send then leaves it out.
    func gatedSource(_ post: PendingChatSend) -> MessageSource? {
        engineInfo?.messageSource == true ? post.declaredSource : nil
    }

    func dispatch(_ post: PendingChatSend, route: PendingChatRoute) async throws -> CreatedRun {
        switch route {
        case .skill(let invocation):
            try await client.invokeSkill(
                conversationID: post.conversationID, messageID: post.id, skillID: invocation.skillID,
                revision: invocation.revision, text: invocation.arguments
            )
        case .literal:
            try await client.sendLiteralSkillText(conversationID: post.conversationID, messageID: post.id, text: post.text)
        case .queued:
            try await dispatchQueued(post)
        case .legacy:
            try await client.sendMessage(
                conversationID: post.conversationID, text: post.text,
                replyTo: replyToField(target: post.replyTarget, conversationID: post.conversationID),
                source: gatedSource(post)
            )
        case .attachments:
            // The attachment and located routes have no `source` field.
            try await client.sendMessage(
                conversationID: post.conversationID, text: post.text,
                attachmentIDs: (post.attachments ?? []).map(\.id), messageID: post.id
            )
        }
    }

    private func dispatchQueued(_ post: PendingChatSend) async throws -> CreatedRun {
        let replyTo = replyToField(target: post.replyTarget, conversationID: post.conversationID)
        // A located send takes its own guarded route (task 460).
        // An engine that no longer lists the feature gets the plain
        // send: the message is never stranded for its location.
        if let location = post.location, let engine = engineInfo,
           engine.supports(.turnLocation) {
            return try await client.sendLocatedMessage(
                conversationID: post.conversationID, text: post.text, messageID: post.id,
                location: location, replyTo: replyTo, engine: engine
            )
        }
        return try await client.sendQueuedMessage(
            conversationID: post.conversationID, text: post.text, messageID: post.id,
            replyTo: replyTo, source: gatedSource(post)
        )
    }
}
