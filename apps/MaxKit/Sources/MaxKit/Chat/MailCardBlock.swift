import SwiftUI

/// A mail card under a reply (task 612): a draft Max saved in the owner's
/// Apple Mail, or a reply to one that came back to this chat.
///
/// The card says what the mail is and that a draft is not sent, and its one
/// button opens the mail in Mail, where the owner edits and sends it. Max has
/// no send action, here or anywhere. The same card draws on the iPhone and in
/// the Mac's chat column; the Mac gets a wider type ramp and a pointer cursor
/// through the plain button style, never a separate layout.
public struct MailCardBlock: View {
    private let card: MailCard

    @Environment(\.openURL) private var openURL

    public init(_ card: MailCard) {
        self.card = card
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            Text(subjectText)
                .font(MaxTheme.TextStyle.rowTitle.font)
                .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                .lineLimit(2)
            if let line = detailLine {
                Text(line)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                    .lineLimit(2)
            }
            if !card.preview.isEmpty {
                Text(card.preview)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.TextStyle.body.colorToken.color)
                    .lineLimit(previewLines)
            }
            Button {
                openURL(card.url)
            } label: {
                Label(String(localized: "Open in Mail", table: "Chat", bundle: .module), systemImage: "envelope")
                    .font(MaxTheme.TextStyle.caption.font)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .overlay(
                        Capsule().stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
                    )
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("mail-card-open")
        }
        .padding(12)
        .frame(maxWidth: maxWidth, alignment: .leading)
        .background(
            MaxTheme.ColorToken.assistantBubble.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(card.kind == .draft ? "mail-card-draft" : "mail-card-reply")
    }

    private var header: some View {
        HStack(spacing: 6) {
            (card.kind == .draft ? MaxIcon.squarePen : MaxIcon.reply)
                .view(size: MaxTheme.Spacing.captionIconSize)
                .accessibilityHidden(true)
            Text(headerText)
            if card.kind == .draft {
                Text(String(localized: "Not sent", table: "Chat", bundle: .module))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                    .accessibilityIdentifier("mail-card-not-sent")
            }
        }
        .font(MaxTheme.TextStyle.caption.font)
        .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
    }

    private var headerText: String {
        card.kind == .draft
            ? String(localized: "Draft in Mail", table: "Chat", bundle: .module)
            : String(localized: "Reply in Mail", table: "Chat", bundle: .module)
    }

    private var subjectText: String {
        card.subject.isEmpty ? String(localized: "(no subject)", table: "Chat", bundle: .module) : card.subject
    }

    /// "To …" on a draft, "From …" on a reply; nothing when unnamed.
    private var detailLine: String? {
        switch card.kind {
        case .draft:
            guard !card.recipients.isEmpty else { return nil }
            let names = card.recipients.joined(separator: ", ")
            return String(localized: "To \(names)", table: "Chat", bundle: .module)
        case .reply:
            guard !card.sender.isEmpty else { return nil }
            return String(localized: "From \(card.sender)", table: "Chat", bundle: .module)
        }
    }

    private var previewLines: Int {
        #if os(macOS)
        4
        #else
        3
        #endif
    }

    /// The Mac's chat column is wide; a card that spans it reads as a banner,
    /// so it keeps a card's width there. The iPhone uses the lane's width.
    private var maxWidth: CGFloat {
        #if os(macOS)
        520
        #else
        .infinity
        #endif
    }
}
