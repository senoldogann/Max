import SwiftUI

/// The reply row at the top of the composer while a message replies to
/// a message or a card (`docs/rich-replies.md`, "The gesture and the
/// chip"): the same quote the sent bubble will carry — an accent bar,
/// the sender ("You" or "Max"), the card's thumbnail and the one-line
/// snippet — and an × that clears it (Escape on the Mac). It sits
/// inside the composer's surface, so the reply and the words answering
/// it read as one thing and nothing floats over the transcript.
/// VoiceOver reads it as one element, "Replying to Max" or "Replying
/// to yourself" with the snippet, and a separate "Clear reply" button.
struct ReplyChip: View {
    let target: ChatReplyTarget
    /// Where the quoted card's picture loads from (task 890).
    let images: CardImageLoader?
    /// The bar's color: the owner's accent, as links and selection use.
    let accent: Color
    let onClear: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 8) {
            RoundedRectangle(cornerRadius: 1.5)
                .fill(accent)
                .frame(width: 3)
                .accessibilityHidden(true)
            if target.quote.itemTitle != nil {
                ReplyThumbnail(quote: target.quote, images: images, size: 32)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(target.quote.isOwnerAuthor ? localized("You", table: "Chat") : localized("Max", table: "Shared"))
                    .font(MaxTheme.TextStyle.caption.font.weight(.semibold))
                    .foregroundStyle(accent)
                Text(verbatim: replyChipTitle(target.quote))
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(spokenLabel))
            .accessibilityIdentifier("reply-chip-label")
            Spacer(minLength: 4)
            Button(action: onClear) {
                MaxIcon.close.view(size: 14)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: MaxTheme.Spacing.minTouchTarget, height: 36)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            #if os(macOS)
                .keyboardShortcut(.escape, modifiers: [])
            #endif
            .accessibilityLabel(Text(localized("Clear reply", table: "Chat")))
            .accessibilityIdentifier("reply-chip-clear")
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reply-chip")
    }

    private var spokenLabel: String {
        let who = target.quote.isOwnerAuthor
            ? String(localized: "Replying to yourself", table: "Chat", bundle: .module)
            : String(localized: "Replying to Max", table: "Chat", bundle: .module)
        return "\(who), \(replyChipTitle(target.quote))"
    }
}

/// The line under the sender: the card's title and price, or the
/// quoted text for a reply to a message.
func replyChipTitle(_ quote: ChatReplyQuote) -> String {
    guard let title = quote.itemTitle else { return markdownPreview(quote.snippet) }
    guard let price = quote.itemPrice else { return title }
    return "\(title) · \(price)"
}

/// The small square a chip or a quote shows for a card (task 890): the
/// shared `CardPicture` at thumbnail size — the card's photo, its site
/// icon, or its kind's outline icon, never a letter. The frame is fixed
/// from the first frame, so nothing jumps while the picture loads.
struct ReplyThumbnail: View {
    let quote: ChatReplyQuote
    let images: CardImageLoader?
    let size: CGFloat

    var body: some View {
        CardPicture(
            imageID: quote.imageID, kind: quote.cardKind, images: images,
            iconSize: (size * 0.45).rounded()
        )
        // A new target in the same chip must not keep the old card's
        // picture while its own loads.
        .id("\(quote.imageID ?? "")|\(quote.cardKind.storedName)")
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        .accessibilityHidden(true)
    }
}
