import SwiftUI

/// One chat bubble.
///
/// Assistant messages sit on the left in `surfaceMuted` without an avatar; the owner's
/// messages sit on the right in `userBubble` with inverted text. See `docs/design.md`,
/// "Screens and components → Chat".
public struct MessageBubble: View {

    @ScaledMetric(relativeTo: .body) private var lineSpacing: CGFloat = 5

    private let message: ChatMessage

    public init(_ message: ChatMessage) {
        self.message = message
    }

    public var body: some View {
        ChatBubbleLane(trailing: message.role.isOwner) {
            bubble
        }
        .accessibilityElement(children: .combine)
    }

    private var bubble: some View {
        Text(attributedText)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(foregroundColor)
            .lineSpacing(lineSpacing)
            .multilineTextAlignment(.leading)
            .textSelection(.enabled)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.vertical, 12)
            .background(
                backgroundColor,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
            )
            .accessibilityLabel(spokenText)
    }

    /// The message with its inline Markdown, links in the `link` token.
    private var attributedText: AttributedString {
        var attributed = MarkdownInline.attributed(message.text)
        let references = MarkdownInline.referenceRanges(in: attributed)
        let runs = attributed.runs.map { ($0.range, $0.link, $0.inlinePresentationIntent) }
        for (range, link, intent) in runs {
            if link != nil {
                attributed[range].foregroundColor = MaxTheme.ColorToken.link.color
                attributed[range].underlineStyle = .none
            } else if intent?.contains(.code) == true {
                attributed[range].font = MaxTheme.TextStyle.code.font
                if !message.role.isOwner {
                    attributed[range].foregroundColor = MaxTheme.ColorToken.textSecondary.color
                }
            }
        }
        for range in references {
            attributed[range].foregroundColor = MaxTheme.ColorToken.link.color
        }
        return attributed
    }

    private var backgroundColor: Color {
        message.role.isOwner
            ? MaxTheme.ColorToken.userBubble.color
            : MaxTheme.ColorToken.surfaceMuted.color
    }

    private var foregroundColor: Color {
        message.role.isOwner
            ? MaxTheme.ColorToken.userBubble.contrastingColor
            : MaxTheme.TextStyle.body.colorToken.color
    }

    /// VoiceOver says who spoke before it reads the text.
    private var spokenText: String {
        message.role.isOwner
            ? String(localized: "You: \(message.text)", bundle: .module) : message.text
    }
}
