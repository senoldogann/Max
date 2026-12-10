import SwiftUI

/// One chat bubble.
///
/// Assistant messages sit on the left in `surfaceMuted` without an avatar; the owner's
/// messages sit on the right in `userBubble` with inverted text. See `docs/design.md`,
/// "Screens and components → Chat".
public struct MessageBubble: View {

    /// The widest a bubble may grow, so a long line stays readable on the Mac.
    private static let maxWidth: CGFloat = 520

    /// Extra line spacing that gives the design's 1.3x line height on `body` text.
    private static let lineSpacing: CGFloat = 5

    /// Padding inside the bubble.
    private static let horizontalPadding: CGFloat = 14
    private static let verticalPadding: CGFloat = 10

    private let message: ChatMessage

    public init(_ message: ChatMessage) {
        self.message = message
    }

    public var body: some View {
        HStack(spacing: 0) {
            if message.role.isOwner {
                Spacer(minLength: MaxTheme.Spacing.screenMargin)
            }
            bubble
            if !message.role.isOwner {
                Spacer(minLength: MaxTheme.Spacing.screenMargin)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var bubble: some View {
        Text(attributedText)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(foregroundColor)
            .lineSpacing(Self.lineSpacing)
            .multilineTextAlignment(.leading)
            .textSelection(.enabled)
            .padding(.horizontal, Self.horizontalPadding)
            .padding(.vertical, Self.verticalPadding)
            .background(
                backgroundColor,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
            )
            // The cap goes outside the background so a short message keeps a short bubble.
            .frame(maxWidth: Self.maxWidth, alignment: message.role.isOwner ? .trailing : .leading)
            .accessibilityLabel(spokenText)
    }

    /// The message with its inline Markdown, links in the `link` token.
    private var attributedText: AttributedString {
        var attributed = MarkdownInline.attributed(message.text)
        let linkRanges = attributed.runs.filter { $0.link != nil }.map(\.range)
        for range in linkRanges {
            attributed[range].foregroundColor = MaxTheme.ColorToken.link.color
            attributed[range].underlineStyle = .none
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
        message.role.isOwner ? "You: \(message.text)" : message.text
    }
}
