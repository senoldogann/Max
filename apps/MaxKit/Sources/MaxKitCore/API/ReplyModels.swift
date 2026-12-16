import Foundation

/// The engine's copy of a card image (`docs/rich-replies.md`, "Images"): the
/// app reads it by id from the engine and never from the card's site.
public struct CardImageOut: Codable, Equatable, Hashable, Sendable {
    public var kind: String
    public var id: String

    public init(kind: String = "media", id: String) {
        self.kind = kind
        self.id = id
    }
}

/// What a create-message body replies to (`docs/rich-replies.md`, "API").
///
/// `item_id` names one `cards` entry; nil targets the whole message.
/// `option_id` names the one card in it by its 1-based place, without
/// which the engine refuses a reply to one card of a longer list
/// (task 275, fixing #566). Nil fields are left out of the JSON.
public struct ReplyToIn: Codable, Equatable, Hashable, Sendable {
    public var messageID: String
    public var itemID: String?
    public var optionID: String?

    public init(messageID: String, itemID: String?, optionID: String? = nil) {
        self.messageID = messageID
        self.itemID = itemID
        self.optionID = optionID
    }

    enum CodingKeys: String, CodingKey {
        case messageID = "message_id"
        case itemID = "item_id"
        case optionID = "option_id"
    }
}

/// The resolved target a stored reply carries on `MessageOut.reply_to`.
/// Every field but the message id is optional, so a quote from an engine
/// that sends less still draws, and `deleted` says the original is gone.
public struct ReplyToOut: Codable, Equatable, Hashable, Sendable {
    public var messageID: String
    public var author: String?
    public var snippet: String?
    public var item: ReplyItemOut?
    public var deleted: Bool?

    public init(
        messageID: String, author: String? = nil, snippet: String? = nil,
        item: ReplyItemOut? = nil, deleted: Bool? = nil
    ) {
        self.messageID = messageID
        self.author = author
        self.snippet = snippet
        self.item = item
        self.deleted = deleted
    }

    enum CodingKeys: String, CodingKey {
        case messageID = "message_id"
        case author, snippet, item, deleted
    }
}

/// The card a reply quotes: its title, price, link and image, as the
/// engine copied them when the reply was written. The link lets the
/// quote tell a place card (a map link) from a plain link when it has
/// no picture to draw (task 890).
public struct ReplyItemOut: Codable, Equatable, Hashable, Sendable {
    public var id: String?
    public var title: String?
    public var subtitle: String?
    public var price: String?
    public var originalPrice: String?
    public var url: String?
    public var image: CardImageOut?

    public init(
        id: String? = nil, title: String? = nil, subtitle: String? = nil,
        price: String? = nil, originalPrice: String? = nil, url: String? = nil,
        image: CardImageOut? = nil
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.price = price
        self.originalPrice = originalPrice
        self.url = url
        self.image = image
    }

    enum CodingKeys: String, CodingKey {
        case id, title, subtitle, price, url, image
        case originalPrice = "original_price"
    }
}
