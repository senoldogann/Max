import Foundation

/// One result card on a reply (docs/rich-replies.md, v1).
///
/// The card is drawn from stored data only: no page is fetched for the app.
/// A tap opens the product detail; its link opens in the in-app browser.
public struct RichCard: Identifiable, Hashable, Sendable {
    /// The tool call that produced this card, plus its position, so two cards
    /// with the same link stay distinct rows.
    public let id: String
    public let title: String
    public let subtitle: String
    public let price: String
    public let url: URL
    /// The price before a discount, struck through beside `price` (task 641).
    public let originalPrice: String?
    /// The engine media id of the card's fetched picture, or nil when
    /// the card draws its letter tile.
    public let imageID: String?
    /// Its 1-based place in the engine's entry: a reply's `option_id`.
    public let place: Int

    public init(
        id: String, title: String, subtitle: String, price: String, url: URL,
        originalPrice: String? = nil, imageID: String? = nil, place: Int = 1
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.price = price
        self.url = url
        self.originalPrice = originalPrice
        self.imageID = imageID
        self.place = place
    }

    /// What the card is, for the outline icon it draws without a picture (task 882).
    package var kind: CardKind {
        CardKind(price: price, originalPrice: originalPrice, url: url)
    }

    /// The letter tile a card without an image draws.
    public var initial: String {
        let source = subtitle.isEmpty ? title : subtitle
        return source.first.map { String($0).uppercased() } ?? "?"
    }
}

/// One `cards` entry: a list of result cards drawn together under the reply.
public struct CardList: Identifiable, Hashable, Sendable {
    /// The entry's id: the `item_id` a reply to one of its cards sends.
    public let id: String
    public let fallback: String
    public let cards: [RichCard]
    /// The engine id of the reply that carries the list, the reply target's
    /// `message_id`. Empty in previews, where nothing is sent.
    public let messageID: String

    public init(id: String, fallback: String, cards: [RichCard], messageID: String = "") {
        self.id = id
        self.fallback = fallback
        self.cards = cards
        self.messageID = messageID
    }
}

/// The only items envelope this build reads. A newer envelope stays unread and
/// the reply draws its text, as docs/rich-replies.md asks.
package let richItemsSchema = 1

/// The card lists a message carries, or none when the envelope is absent,
/// newer, or holds no card the app can draw.
package func cardLists(from message: MessageOut) -> [CardList] {
    guard message.itemsSchema == richItemsSchema, let items = message.items else { return [] }
    return items.compactMap { item in
        guard item.type == "cards", let cards = item.cards, !cards.isEmpty else { return nil }
        let rich = cards.enumerated().compactMap { index, card -> RichCard? in
            guard let url = URL(string: card.url), url.scheme == "https", url.host != nil else {
                return nil
            }
            return RichCard(
                id: "\(item.id):\(index + 1):\(card.url)",
                title: card.title,
                subtitle: card.subtitle,
                price: card.price,
                url: url,
                originalPrice: card.originalPrice.flatMap { $0.isEmpty ? nil : $0 },
                imageID: cardImageID(card.image),
                place: index + 1
            )
        }
        return rich.isEmpty
            ? nil : CardList(id: item.id, fallback: item.fallback, cards: rich, messageID: message.id)
    }
}

/// The reply text without the plain card lines the engine adds for readers
/// that cannot draw cards. The lines are still there for an old app, search
/// and Voice; this app has the cards, so it does not repeat them.
func textWithoutCardFallback(_ text: String, cardLists: [CardList]) -> String {
    textWithoutItemFallback(text, fallbacks: cardLists.map(\.fallback))
}

/// The reply text without the plain lines the engine adds for readers that
/// cannot draw the items: one line per card and one for a question, after a
/// blank line. The lines stay for an old app, search and Voice; this app has
/// the items, so it does not repeat them.
package func textWithoutItemFallback(_ text: String, fallbacks: [String]) -> String {
    let lines = fallbacks.filter { !$0.isEmpty }.joined(separator: "\n")
    guard !lines.isEmpty else { return text }
    if text == lines { return "" }
    if text.hasSuffix("\n\n" + lines) {
        return String(text.dropLast(lines.count + 2))
    }
    return text
}

/// The media id a card's image names, or nil when it names none this
/// build can load: only the `media` kind, and an id that is a UUID,
/// the shape the engine mints, since the id goes into a request
/// path. The canonical lowercase form is what the engine stored.
func cardImageID(_ image: CardImageOut?) -> String? {
    guard let image, image.kind == "media", let uuid = UUID(uuidString: image.id)
    else { return nil }
    return uuid.uuidString.lowercased()
}
