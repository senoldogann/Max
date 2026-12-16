import Foundation

/// What a result card is, for the outline icon it draws when it has no
/// picture (task 882). Read from the card itself: a price makes it a
/// product, a map link a place, anything else a link.
package enum CardKind: Equatable, Sendable {
    case product
    case place
    case link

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
