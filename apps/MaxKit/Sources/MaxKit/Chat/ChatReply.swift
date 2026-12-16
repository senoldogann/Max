import Foundation

/// The quote a reply draws above the owner's text, and the chip above the
/// composer before it is sent (`docs/rich-replies.md`, "Replying to a
/// message"). Codable because a queued message keeps it in the journal, so
/// its bubble draws the quote again after a relaunch.
public struct ChatReplyQuote: Codable, Hashable, Sendable {
    /// Whether the owner wrote the original; false for Max.
    public var isOwnerAuthor: Bool
    /// Up to 160 characters of the original's text; may be empty for a card.
    public var snippet: String
    public var itemTitle: String?
    public var itemPrice: String?
    /// The engine media id of the card's image, when it has one.
    public var imageID: String?
    /// What kind of card it quotes (`CardKind.storedName`), for the
    /// thumbnail's outline icon when it has no picture (task 890); nil
    /// in a journal written before it, and for a message quote.
    public var itemKind: String?
    /// The original was deleted; the quote says so instead of its text.
    public var deleted: Bool
    /// The original's id, so tapping the quote scrolls to it; nil when
    /// the engine id does not parse, and in a journal written before
    /// task 275, which decodes with no target.
    public var targetID: UUID?

    public init(
        isOwnerAuthor: Bool, snippet: String, itemTitle: String? = nil,
        itemPrice: String? = nil, imageID: String? = nil, itemKind: String? = nil,
        deleted: Bool = false, targetID: UUID? = nil
    ) {
        self.isOwnerAuthor = isOwnerAuthor
        self.snippet = snippet
        self.itemTitle = itemTitle
        self.itemPrice = itemPrice
        self.imageID = imageID
        self.itemKind = itemKind
        self.deleted = deleted
        self.targetID = targetID
    }

    /// The letter the stable app's quote tile drew (task 921): written
    /// on encode for old readers, whose `ChatReplyQuote` requires
    /// `initial`, and never read or drawn by this build. Without it a
    /// pending quoted reply written here makes the stable store abort
    /// loading the whole journal after a rollback, and its send queue
    /// fails closed.
    var legacyInitial: String {
        let source = itemTitle.flatMap { $0.isEmpty ? nil : $0 } ?? snippet
        return source.first.map { String($0).uppercased() } ?? "?"
    }

    private enum CodingKeys: String, CodingKey {
        case isOwnerAuthor, snippet, itemTitle, itemPrice, imageID
        case itemKind, initial, deleted, targetID
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        isOwnerAuthor = try container.decode(Bool.self, forKey: .isOwnerAuthor)
        snippet = try container.decode(String.self, forKey: .snippet)
        itemTitle = try container.decodeIfPresent(String.self, forKey: .itemTitle)
        itemPrice = try container.decodeIfPresent(String.self, forKey: .itemPrice)
        imageID = try container.decodeIfPresent(String.self, forKey: .imageID)
        itemKind = try container.decodeIfPresent(String.self, forKey: .itemKind)
        // `initial` is the stable app's letter tile: accepted, ignored.
        _ = try container.decodeIfPresent(String.self, forKey: .initial)
        deleted = try container.decode(Bool.self, forKey: .deleted)
        targetID = try container.decodeIfPresent(UUID.self, forKey: .targetID)
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(isOwnerAuthor, forKey: .isOwnerAuthor)
        try container.encode(snippet, forKey: .snippet)
        try container.encodeIfPresent(itemTitle, forKey: .itemTitle)
        try container.encodeIfPresent(itemPrice, forKey: .itemPrice)
        try container.encodeIfPresent(imageID, forKey: .imageID)
        try container.encodeIfPresent(itemKind, forKey: .itemKind)
        try container.encode(legacyInitial, forKey: .initial)
        try container.encode(deleted, forKey: .deleted)
        try container.encodeIfPresent(targetID, forKey: .targetID)
    }

    /// The quoted card's kind for its thumbnail: the stored kind, else
    /// what its price alone proves (a priced card is a product).
    var cardKind: CardKind {
        if let itemKind, let kind = CardKind(storedName: itemKind) { return kind }
        return (itemPrice?.isEmpty == false) ? .product : .link
    }
}

/// The card the owner is replying to: what the create body sends and what
/// the chip and the queued bubble draw. It names its chat, so a target set
/// in one chat never rides a message sent in another.
public struct ChatReplyTarget: Codable, Hashable, Sendable, Identifiable {
    public var conversationID: String
    public var reply: ReplyToIn
    public var quote: ChatReplyQuote

    public var id: String {
        "\(reply.messageID):\(reply.itemID ?? ""):\(reply.optionID ?? "")"
    }

    public init(conversationID: String, reply: ReplyToIn, quote: ChatReplyQuote) {
        self.conversationID = conversationID
        self.reply = reply
        self.quote = quote
    }
}

/// The target a card sets: message id, entry id (`item_id`) and the
/// card's 1-based place (`option_id`), quoted with its title and price.
func cardReplyTarget(for card: RichCard, in list: CardList, conversationID: String) -> ChatReplyTarget {
    return ChatReplyTarget(
        conversationID: conversationID,
        reply: ReplyToIn(messageID: list.messageID, itemID: list.id, optionID: String(card.place)),
        quote: ChatReplyQuote(
            isOwnerAuthor: false, snippet: "", itemTitle: card.title,
            itemPrice: card.price.isEmpty ? nil : card.price,
            imageID: card.imageID,
            itemKind: card.kind.storedName,
            targetID: try? uuid(fromHex: list.messageID)
        )
    )
}

/// The chip's snippet: folded to one line, cut at 160 characters,
/// the rule the engine resolves a stored quote with.
func replySnippet(_ text: String) -> String {
    let folded = text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    guard folded.count > 160 else { return folded }
    return String(folded.prefix(159)) + "…"
}

/// The target a whole message sets (task 275): its engine id alone,
/// quoted with its snippet, or its first card/question/mail subject
/// when it has no text.
func messageReplyTarget(for message: ChatMessage, conversationID: String) -> ChatReplyTarget {
    let named = message.cardLists.first?.cards.first?.title
        ?? message.questions.first?.question ?? message.mailCards.first?.subject
        ?? message.messageDraftCards.first?.preview
        ?? (message.pictures.isEmpty
            ? "" : String(localized: "Picture", table: "Chat", bundle: .module))
    let text = message.text.trimmingCharacters(in: .whitespacesAndNewlines)
    let snippet = replySnippet(text.isEmpty ? named : message.text)
    return ChatReplyTarget(
        conversationID: conversationID,
        reply: ReplyToIn(messageID: engineMessageID(message.id), itemID: nil),
        quote: ChatReplyQuote(
            isOwnerAuthor: message.role.isOwner, snippet: snippet,
            targetID: message.id
        )
    )
}

/// The `reply_to` a send carries: the target's, only when it belongs to the
/// chat the message goes to. Nil leaves the field out of the body.
func replyToField(target: ChatReplyTarget?, conversationID: String) -> ReplyToIn? {
    guard let target, target.conversationID == conversationID else { return nil }
    return target.reply
}

/// The quote a stored reply draws, from the engine's resolved target.
func chatReplyQuote(from out: ReplyToOut) -> ChatReplyQuote {
    let item = out.item
    // The same kind rule the card itself uses (task 890): a price makes
    // a product, a map link a place, anything else a link. An engine
    // that sends no url leaves only the price to go by.
    let kind = item.map { item in
        item.url.flatMap { URL(string: $0) }.map {
            CardKind(price: item.price ?? "", originalPrice: item.originalPrice, url: $0)
        } ?? (!(item.price ?? "").isEmpty || !(item.originalPrice ?? "").isEmpty
            ? CardKind.product : .link)
    }
    return ChatReplyQuote(
        isOwnerAuthor: out.author == "user" || out.author == "owner",
        snippet: String((out.snippet ?? "").prefix(160)),
        itemTitle: item?.title.flatMap { $0.isEmpty ? nil : $0 },
        itemPrice: item?.price.flatMap { $0.isEmpty ? nil : $0 },
        imageID: item?.image?.id,
        itemKind: kind?.storedName,
        deleted: out.deleted == true,
        targetID: try? uuid(fromHex: out.messageID)
    )
}
