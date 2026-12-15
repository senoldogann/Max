import Foundation

/// One mail card on a reply (task 612): a draft Max saved in the owner's
/// Apple Mail, or a reply to one that came back to this chat.
///
/// Max never sends mail. The card's only action opens the mail in Mail,
/// where the owner edits and sends a draft themselves.
public struct MailCard: Identifiable, Hashable, Sendable {
    public enum Kind: Hashable, Sendable {
        case draft
        case reply
    }

    public let id: String
    public let kind: Kind
    public let subject: String
    /// The draft's recipients; empty on a reply.
    public let recipients: [String]
    /// The start of the draft's text; empty on a reply.
    public let preview: String
    /// Who sent the reply; empty on a draft.
    public let sender: String
    public let fallback: String
    /// Where the card opens: the mail itself, or Mail when its id is unknown.
    public let url: URL

    public init(
        id: String,
        kind: Kind,
        subject: String,
        recipients: [String],
        preview: String,
        sender: String,
        fallback: String,
        url: URL
    ) {
        self.id = id
        self.kind = kind
        self.subject = subject
        self.recipients = recipients
        self.preview = preview
        self.sender = sender
        self.fallback = fallback
        self.url = url
    }
}

/// The characters a Message-ID keeps unescaped in Mail's address.
private let messageIDAllowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "@.-_"))

/// Mail's own address for one message, `message://%3C<id>%3E`, which opens it
/// in Mail on the Mac and on the iPhone; plain `message://` opens Mail when the
/// id is unknown or unusable.
func mailMessageURL(messageID: String?) -> URL? {
    guard let messageID, !messageID.isEmpty,
        messageID.unicodeScalars.allSatisfy({ $0.value > 0x20 && $0.value < 0x7F }),
        !messageID.contains("<"), !messageID.contains(">"),
        let encoded = "<\(messageID)>".addingPercentEncoding(withAllowedCharacters: messageIDAllowed)
    else {
        return URL(string: "message://")
    }
    return URL(string: "message://\(encoded)")
}

/// The mail cards a message carries, or none when the envelope is absent,
/// newer, or holds no mail card this build can draw.
func mailCards(from message: MessageOut) -> [MailCard] {
    guard message.itemsSchema == richItemsSchema, let items = message.items else { return [] }
    return items.compactMap { item in
        let kind: MailCard.Kind
        switch item.type {
        case "mail_draft": kind = .draft
        case "mail_reply":
            // A reply always names its mail; one without an id is not drawn.
            guard item.messageID?.isEmpty == false else { return nil }
            kind = .reply
        default: return nil
        }
        guard let url = mailMessageURL(messageID: item.messageID) else { return nil }
        return MailCard(
            id: item.id,
            kind: kind,
            subject: item.subject ?? "",
            recipients: kind == .draft ? (item.to ?? []) : [],
            preview: kind == .draft ? (item.preview ?? "") : "",
            sender: kind == .reply ? (item.sender ?? "") : "",
            fallback: item.fallback,
            url: url
        )
    }
}
