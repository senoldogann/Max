import SwiftUI

/// The quote inside an owner bubble that replies to a card or a message
/// (`docs/rich-replies.md`, "The gesture and the chip"): an inset with a
/// bar, the sender, the card's thumbnail, its title and price or the
/// quoted text, or "Original message was deleted" alone, naming no
/// sender for a message that is gone. Part of the bubble, in its own
/// text color; VoiceOver reads it with the bubble, and its "Go to
/// original" custom action does what a tap does here.
struct ReplyQuoteView: View {
    let quote: ChatReplyQuote
    let foreground: Color
    /// How far the quote's text and inset plate are dimmed (task 920).
    var ink = MaxContrast.SecondaryInk(textOpacity: 0.85, insetOpacity: 0.08)
    /// Where the quoted card's picture loads from (task 890).
    var images: CardImageLoader? = nil
    /// Scrolls to the original; nil when it is deleted or unknown.
    var onTap: (() -> Void)? = nil

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            RoundedRectangle(cornerRadius: 1.5)
                .fill(foreground.opacity(0.5))
                .frame(width: 3)
            if !quote.deleted, quote.itemTitle != nil {
                ReplyThumbnail(quote: quote, images: images, size: 32)
            }
            VStack(alignment: .leading, spacing: 2) {
                if !quote.deleted {
                    Text(quote.isOwnerAuthor ? localized("You", table: "Chat") : localized("Max", table: "Shared"))
                        .font(MaxTheme.TextStyle.caption.font.weight(.semibold))
                }
                Text(verbatim: quote.deleted ? deletedText : replyChipTitle(quote))
                    .font(MaxTheme.TextStyle.caption.font)
                    .lineLimit(2)
            }
            .foregroundStyle(foreground.opacity(ink.textOpacity))
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(8)
        .background(foreground.opacity(ink.insetOpacity), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture { onTap?() }
        .maxPointerCursor(when: onTap != nil && !quote.deleted)
        .accessibilityIdentifier("chat-reply-quote")
    }

    private var deletedText: String {
        String(localized: "Original message was deleted", table: "Chat", bundle: .module)
    }
}

/// What VoiceOver says the owner replied to, before the message's text.
func replyQuoteSpokenTitle(_ quote: ChatReplyQuote) -> String {
    if quote.deleted {
        return String(localized: "Original message was deleted", table: "Chat", bundle: .module)
    }
    let title = replyChipTitle(quote)
    return title.isEmpty ? String(localized: "Max", table: "Shared", bundle: .module) : title
}
