import SwiftUI

/// The chip above the composer while a message replies to a message
/// or a card (`docs/rich-replies.md`, "The gesture and the chip"):
/// who it answers, the snippet or card title, and an × that clears
/// it (Escape on the Mac). VoiceOver reads it as one element with a
/// separate "Clear reply" button.
struct ReplyChip: View {
    let target: ChatReplyTarget
    let onClear: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            if target.quote.itemTitle != nil {
                ReplyThumbnail(quote: target.quote, size: 36)
            } else {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
                    .overlay(
                        MaxIcon.reply.view(size: 16)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    )
                    .frame(width: 36, height: 36)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(
                    target.quote.isOwnerAuthor
                        ? localized("Replying to yourself", table: "Chat")
                        : localized("Replying to Max", table: "Chat")
                )
                .font(MaxTheme.TextStyle.caption.font)
                .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                Text(verbatim: replyChipTitle(target.quote))
                    .font(MaxTheme.TextStyle.rowSubtitle.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .lineLimit(2)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("reply-chip-label")
            Spacer(minLength: 8)
            Button(action: onClear) {
                MaxIcon.close.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(MaxPressedOpacityStyle())
            #if os(macOS)
                .keyboardShortcut(.escape, modifiers: [])
            #endif
            .accessibilityLabel(Text(localized("Clear reply", table: "Chat")))
            .accessibilityIdentifier("reply-chip-clear")
        }
        .padding(.leading, 8)
        .padding(.vertical, 2)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("reply-chip")
    }
}

/// The line under "Replying to Max": the card's title and price, or the
/// quoted text for a reply to a message.
func replyChipTitle(_ quote: ChatReplyQuote) -> String {
    guard let title = quote.itemTitle else { return quote.snippet }
    guard let price = quote.itemPrice else { return title }
    return "\(title) · \(price)"
}

/// The small square a chip or a quote shows for a card: the site's initial
/// on `surfaceMuted`, as the card tile draws it until it carries an image.
struct ReplyThumbnail: View {
    let quote: ChatReplyQuote
    let size: CGFloat

    var body: some View {
        RoundedRectangle(cornerRadius: 8, style: .continuous)
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
            .overlay(
                Text(verbatim: quote.initial)
                    .font(MaxTheme.TextStyle.caption.font.weight(.semibold))
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
            )
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}
