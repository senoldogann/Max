import SwiftUI

/// One product in the detail view (task 642): the large picture, the
/// brand or store, the title, the price with the original price struck
/// through, and the actions. The picture is the engine's copy of the card
/// image by media id, like the card tile; until the app reads one, the
/// site's initial on `surfaceMuted` stands in, as on the card.
struct CardDetailPage: View {
    let card: RichCard
    let index: Int
    let onBuy: () -> Void
    let onReply: () -> Void

    @Environment(\.openURL) private var openURL

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                CardDetailPicture(card: card)
                facts
                actions
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, 24)
            .readableColumn()
        }
        .scrollIndicators(.hidden)
        .accessibilityIdentifier("card-detail-page-\(index)")
    }

    private var facts: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !card.subtitle.isEmpty {
                Text(verbatim: card.subtitle)
                    .font(MaxTheme.TextStyle.rowSubtitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowSubtitle.colorToken.color)
                    .lineLimit(2)
            }
            Text(verbatim: card.title)
                .font(MaxTheme.TextStyle.profileName.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .fixedSize(horizontal: false, vertical: true)
            if !card.price.isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(verbatim: card.price)
                        .font(MaxTheme.TextStyle.rowTitle.font)
                        .monospacedDigit()
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    if let original = card.originalPrice {
                        Text(verbatim: original)
                            .font(MaxTheme.TextStyle.caption.font)
                            .monospacedDigit()
                            .strikethrough()
                            .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                            .accessibilityLabel(Text(localized("Was \(original)", table: "Chat")))
                            .accessibilityIdentifier("card-detail-original-price")
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var actions: some View {
        VStack(spacing: 12) {
            Button(action: onBuy) {
                Label {
                    Text(localized("Buy with Max", table: "Chat"))
                } icon: {
                    MaxIcon.shoppingBag.view(size: 20)
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(MaxPrimaryCapsuleStyle())
            .accessibilityIdentifier("card-detail-buy")
            HStack(spacing: 12) {
                Button {
                    openURL(card.url)
                } label: {
                    Label {
                        Text(localized("Open page", table: "Chat"))
                    } icon: {
                        MaxIcon.externalLink.view(size: 20)
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .accessibilityIdentifier("card-detail-open")
                CardDetailRoundButton(icon: .reply, label: localized("Reply", table: "Push"), action: onReply)
                    .accessibilityIdentifier("card-detail-reply")
                CardDetailMoreMenu(card: card)
            }
        }
    }
}

/// The detail's large picture: the site's initial on `surfaceMuted` until
/// the card carries an image the app reads from the engine.
struct CardDetailPicture: View {
    let card: RichCard

    var body: some View {
        RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
            .overlay(
                Text(verbatim: card.initial)
                    .font(.system(size: 72, weight: .semibold))
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
            )
            .aspectRatio(1, contentMode: .fit)
            .frame(maxWidth: .infinity, maxHeight: 360)
            .accessibilityHidden(true)
    }
}

/// A 44 pt chrome circle with one icon and a spoken label.
struct CardDetailRoundButton: View {
    let icon: MaxIcon
    let label: LocalizedStringResource
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            icon.view(size: 20)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
                .maxRaisedSurface(Circle(), fill: .surface, border: .separator)
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(Text(label))
        .help(Text(label))
    }
}

/// The `…` menu: copy the link, share the card.
private struct CardDetailMoreMenu: View {
    let card: RichCard

    var body: some View {
        Menu {
            Button {
                copyToClipboard(card.url.absoluteString)
            } label: {
                Label { Text(localized("Copy link", table: "Chat")) } icon: { MaxIcon.copy.image }
            }
            .accessibilityIdentifier("card-detail-copy-link")
            ShareLink(item: card.url, message: Text(verbatim: card.title)) {
                Label { Text(localized("Share", table: "Chat")) } icon: { MaxIcon.share.image }
            }
            .accessibilityIdentifier("card-detail-share")
        } label: {
            MaxIcon.more.view(size: 20)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
                .maxRaisedSurface(Circle(), fill: .surface, border: .separator)
                .contentShape(Circle())
        }
        .menuStyle(.button)
        .buttonStyle(MaxPressedOpacityStyle())
        .menuIndicator(.hidden)
        .accessibilityLabel(Text(localized("More", table: "Shared")))
        .accessibilityIdentifier("card-detail-more")
    }
}
