import SwiftUI

/// The result cards under a reply: one tappable row per card.
///
/// A card is one button. A tap opens the link in the system browser; Max never
/// opens a WebView. A card without an image draws a letter tile, so the list
/// never has a hole in it.
public struct CardsBlock: View {
    private let list: CardList
    /// Where a card's fetched picture loads from, or nil in previews:
    /// every card then draws its letter tile.
    private let images: CardImageLoader?

    @Environment(\.openURL) private var openURL

    public init(_ list: CardList, images: CardImageLoader? = nil) {
        self.list = list
        self.images = images
    }

    public var body: some View {
        LazyVStack(spacing: 8) {
            ForEach(list.cards) { card in
                Button {
                    openURL(card.url)
                } label: {
                    row(card)
                }
                .buttonStyle(.plain)
                // A button is already one element; its label replaces the
                // row's texts, so VoiceOver stops once per card.
                .accessibilityLabel(spoken(card))
            }
        }
    }

    private func row(_ card: RichCard) -> some View {
        HStack(spacing: 12) {
            tile(card)
            VStack(alignment: .leading, spacing: 2) {
                Text(card.title)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .lineLimit(3)
                if !card.subtitle.isEmpty {
                    Text(card.subtitle)
                        .font(MaxTheme.TextStyle.caption.font)
                        .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                        .lineLimit(2)
                }
            }
            Spacer(minLength: 8)
            if !card.price.isEmpty {
                Text(card.price)
                    .font(MaxTheme.TextStyle.caption.font)
                    .monospacedDigit()
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
            }
            Image(systemName: "chevron.right")
                .font(.caption)
                .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.assistantBubble.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        // The bubble behind the card uses the same fill, so a hairline outline
        // is what shows where one card ends and the next begins.
        .overlay(
            RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
        )
        .contentShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
    }

    private func tile(_ card: RichCard) -> some View {
        CardTile(card: card, images: images, size: tileSize)
    }

    private var tileSize: CGFloat {
        #if os(macOS)
        72
        #else
        64
        #endif
    }

    /// Title, subtitle, price, then where the tap goes, so no card is silent.
    private func spoken(_ card: RichCard) -> String {
        var parts = [card.title]
        if !card.subtitle.isEmpty { parts.append(card.subtitle) }
        if !card.price.isEmpty { parts.append(card.price) }
        parts.append(String(localized: "Open browser", bundle: .module))
        return parts.joined(separator: ", ")
    }
}

/// One card's picture slot: the fetched picture when it loads, the
/// site's initial while it loads and when it cannot be had, so the
/// row never has a hole and never shifts (task 626). Decorative: the
/// card's spoken label already names it.
private struct CardTile: View {
    let card: RichCard
    let images: CardImageLoader?
    let size: CGFloat

    @State private var picture: CGImage?

    var body: some View {
        RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            .fill(MaxTheme.ColorToken.assistantBubble.color)
            .overlay {
                if let picture {
                    Image(decorative: picture, scale: 1)
                        .resizable()
                        .scaledToFill()
                } else {
                    Text(card.initial)
                        .font(MaxTheme.TextStyle.rowTitle.font)
                        .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                }
            }
            .frame(width: size, height: size)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                    .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
            )
            .accessibilityHidden(true)
            .task(id: loadKey) { await load() }
    }

    /// Reloads when the card or the engine's capability changes: a
    /// version answer arriving after first paint must not leave the
    /// letter tile up for good.
    private var loadKey: String {
        "\(card.imageID ?? "")|\(images?.isAvailable == true)"
    }

    private func load() async {
        picture = nil
        guard let images, let imageID = card.imageID else { return }
        picture = await images.picture(id: imageID)
    }
}
