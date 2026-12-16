import SwiftUI

/// One result card's picture (task 882), the one view the single-card tile,
/// the sideways row, the product detail and the reply thumbnail (task 890)
/// all draw.
///
/// The item's own picture fills the slot; a site icon (a picture the engine
/// stored at icon size) sits whole in the middle; a card with neither draws
/// the outline icon for its kind. Never a letter. The slot's fill and size
/// are fixed from the first frame, so nothing shifts when the picture
/// arrives. The caller gives the frame and the clip shape. Decorative: the
/// card's spoken label already names it.
struct CardPicture: View {
    let imageID: String?
    let kind: CardKind
    let images: CardImageLoader?
    /// The kind icon's side, in points; a site icon draws at twice this.
    let iconSize: CGFloat

    init(card: RichCard, images: CardImageLoader?, iconSize: CGFloat) {
        self.init(imageID: card.imageID, kind: card.kind, images: images, iconSize: iconSize)
    }

    init(imageID: String?, kind: CardKind, images: CardImageLoader?, iconSize: CGFloat) {
        self.imageID = imageID
        self.kind = kind
        self.images = images
        self.iconSize = iconSize
    }

    /// Keyed by `loadKey` (task 894): a reused view clears the
    /// previous card's picture the moment its key changes, and a
    /// fetch that answers late for an old key never publishes.
    @State private var slot = CardPictureSlot<CGImage>()

    private var content: CardPictureContent {
        CardPictureContent(
            hasImage: imageID != nil, load: slot.load(for: loadKey), kind: kind)
    }

    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
            .overlay { drawn }
            .clipped()
            .accessibilityHidden(true)
            .task(id: loadKey) { await fetch() }
    }

    @ViewBuilder private var drawn: some View {
        switch content {
        case .waiting:
            EmptyView()
        case .photo:
            if let picture = slot.picture(for: loadKey) {
                Image(decorative: picture, scale: 1)
                    .resizable()
                    .scaledToFill()
            }
        case .siteIcon:
            if let picture = slot.picture(for: loadKey) {
                Image(decorative: picture, scale: 1)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
                    .frame(width: iconSize * 2, height: iconSize * 2)
                    .clipShape(RoundedRectangle(cornerRadius: iconSize * 0.45, style: .continuous))
            }
        case let .kindIcon(kind):
            kind.icon.view(size: iconSize)
                .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
        }
    }

    /// Reloads when the card or the engine's capability changes: a version
    /// answer arriving after first paint must not leave the kind icon up
    /// for good.
    private var loadKey: String {
        "\(imageID ?? "")|\(images?.isAvailable == true)"
    }

    private func fetch() async {
        // The task is cancelled when the key changes; a cancelled
        // fetch that starts late must not turn the slot back to its
        // old key, and one that answers late must not publish.
        guard !Task.isCancelled else { return }
        let key = loadKey
        slot.begin(key: key)
        guard let imageID, let images, images.isAvailable else {
            slot.markUnavailable(key: key)
            return
        }
        let found = await images.picture(id: imageID)
        guard !Task.isCancelled else { return }
        slot.publish(
            found,
            load: found.map { .loaded(width: $0.width, height: $0.height) } ?? .unavailable,
            for: key)
    }
}

extension CardKind {
    /// The outline icon a card of this kind draws without a picture.
    var icon: MaxIcon {
        switch self {
        case .product: .shoppingBag
        case .place: .mapPin
        case .link: .globe
        }
    }
}
