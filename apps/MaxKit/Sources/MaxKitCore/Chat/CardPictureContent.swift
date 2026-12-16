import Foundation

/// What a result card is, for the outline icon it draws when it has no
/// picture (task 882). Read from the card itself: a price makes it a
/// product, a map link a place, anything else a link.
package enum CardKind: Equatable, Sendable {
    case product
    case place
    case link

    /// The name a reply quote stores for this kind (task 890), so its
    /// thumbnail draws the same outline icon the card would.
    package var storedName: String {
        switch self {
        case .product: "product"
        case .place: "place"
        case .link: "link"
        }
    }

    package init?(storedName: String) {
        switch storedName {
        case "product": self = .product
        case "place": self = .place
        case "link": self = .link
        default: return nil
        }
    }

    package init(price: String, originalPrice: String?, url: URL) {
        if !price.isEmpty || !(originalPrice ?? "").isEmpty {
            self = .product
        } else if isMapLink(url) {
            self = .place
        } else {
            self = .link
        }
    }
}

/// Whether `url` opens a map: a maps host, or a `/maps` path on a host
/// that serves maps beside other things.
package func isMapLink(_ url: URL) -> Bool {
    guard let host = url.host?.lowercased() else { return false }
    let bare = host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
    let mapHosts: Set<String> = [
        "maps.apple.com", "maps.app.goo.gl", "openstreetmap.org", "osm.org", "maps.yandex.com",
    ]
    if mapHosts.contains(bare) || bare.hasPrefix("maps.google.") { return true }
    let path = url.path.lowercased()
    let mapsPath = path == "/maps" || path.hasPrefix("/maps/")
    return mapsPath && (bare.hasPrefix("google.") || bare == "goo.gl" || bare.hasPrefix("yandex."))
}

/// Where one card's picture load stands.
package enum CardPictureLoad: Equatable, Sendable {
    /// Asked for and not answered yet.
    case pending
    /// Decoded, at this pixel size.
    case loaded(width: Int, height: Int)
    /// Not to be had: no loader, the engine cannot serve it, or the load failed.
    case unavailable
}

/// One card picture slot's load, keyed by the request that fills it
/// (task 894). Lazy rails reuse a view for a different card, and a
/// fetch already in flight does not stop when the key changes, so the
/// slot owns both rules: beginning a load for a new key clears the
/// previous card's picture at once, and a result publishes only while
/// its key is still the slot's key. A late answer for an old key is
/// dropped, never drawn on the new card.
package struct CardPictureSlot<Value> {
    /// The current key's picture, nil while it loads or when it
    /// cannot be had. Never another key's picture.
    package private(set) var picture: Value?
    package private(set) var load: CardPictureLoad = .pending
    private var key: String?

    package init() {}

    /// What a view asking for `key` may draw: the picture only while
    /// the slot holds that key. Between a key change and the new
    /// load's `begin`, the slot still holds the old key, and this
    /// gate is what keeps its picture off the new card's first frame.
    package func picture(for key: String) -> Value? {
        key == self.key ? picture : nil
    }

    /// The load state a view asking for `key` may draw by: a slot
    /// holding another key reads as still waiting.
    package func load(for key: String) -> CardPictureLoad {
        key == self.key ? load : .pending
    }

    /// Starts the load for `key`. A different key clears the picture
    /// and waits on the empty slot; the same key keeps what it has,
    /// so a restarted task does not flicker.
    package mutating func begin(key: String) {
        guard key != self.key else { return }
        self.key = key
        picture = nil
        load = .pending
    }

    /// Records that `key`'s picture cannot be had, if `key` is still
    /// the slot's. A stale refusal leaves the current load alone.
    package mutating func markUnavailable(key: String) {
        guard key == self.key else { return }
        picture = nil
        load = .unavailable
    }

    /// Publishes a fetch's result when `key` is still the slot's;
    /// returns whether it landed. A held response for a key the slot
    /// has moved past is refused whole: picture and load alike.
    @discardableResult
    package mutating func publish(
        _ picture: Value?, load: CardPictureLoad, for key: String
    ) -> Bool {
        guard key == self.key else { return false }
        self.picture = picture
        self.load = load
        return true
    }
}

/// What a card's picture slot draws (task 882). Never a letter: the owner
/// saw the site's initial on cards and asked for the item's own picture,
/// else the site's logo, else an outline icon for the card's kind.
package enum CardPictureContent: Equatable, Sendable {
    /// Nothing yet, on the slot's own fill at its final size, so nothing
    /// shifts when the picture arrives.
    case waiting
    /// The item's own picture, filling the slot.
    case photo
    /// The site's icon, small and whole in the middle of the slot.
    case siteIcon
    /// The outline icon for the card's kind.
    case kindIcon(CardKind)

    /// The longest side, in pixels, at or under which a picture is an
    /// icon rather than a photo: a site's touch icon is 180 px, and a
    /// product picture reaches the loader at its 512 px thumbnail size.
    package static let iconMaxPixels = 256

    package init(hasImage: Bool, load: CardPictureLoad, kind: CardKind) {
        guard hasImage else {
            self = .kindIcon(kind)
            return
        }
        switch load {
        case .pending:
            self = .waiting
        case .unavailable:
            self = .kindIcon(kind)
        case let .loaded(width, height):
            self = max(width, height) <= Self.iconMaxPixels ? .siteIcon : .photo
        }
    }
}
