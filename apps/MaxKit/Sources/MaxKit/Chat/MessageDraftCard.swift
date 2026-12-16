import Foundation

/// One message draft card on a reply (task 866): a draft Max saved for the
/// owner, sent, edited or discarded from the card.
public struct MessageDraftCard: Identifiable, Hashable, Sendable {
    public let id: String
    public let recipient: String
    public let preview: String
    public let fallback: String

    public init(id: String, recipient: String, preview: String, fallback: String) {
        self.id = id
        self.recipient = recipient
        self.preview = preview
        self.fallback = fallback
    }
}

/// The message draft cards a message carries, or none when the envelope is
/// absent, newer, or holds no message draft this build can draw.
func messageDraftCards(from message: MessageOut) -> [MessageDraftCard] {
    guard message.itemsSchema == richItemsSchema, let items = message.items else { return [] }
    return items.compactMap { item in
        guard item.type == "message_draft", !item.id.isEmpty else { return nil }
        return MessageDraftCard(
            id: item.id,
            recipient: item.to?.first ?? "",
            preview: item.preview ?? "",
            fallback: item.fallback
        )
    }
}

/// What one tap on a message draft card asks the engine to do.
public enum MessageDraftAction: Sendable, Equatable {
    case load
    case send(revision: String)
    case edit(String)
    case discard
}

/// The card's reviewed draft: preview only until GET loads the full text and
/// the revision Send must carry. Edit always starts from the loaded full text.
struct MessageDraftReviewState {
    var status: MessageDraftStatus = .pending
    var recipient: String
    var text: String
    var editText: String
    var revision: String?
    var isLoaded = false
    var isEditing = false

    init(card: MessageDraftCard) {
        recipient = card.recipient
        text = card.preview
        editText = card.preview
    }

    var sendRevision: String? {
        guard isLoaded, let revision, !revision.isEmpty else { return nil }
        return revision
    }

    mutating func apply(_ updated: MessageDraftOut) {
        status = updated.status
        recipient = updated.to
        text = updated.text
        editText = updated.text
        revision = updated.revision
        isLoaded = true
        isEditing = false
    }

    mutating func beginEdit() {
        guard isLoaded else { return }
        editText = text
        isEditing = true
    }
}
