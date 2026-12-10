import SwiftUI

/// One chat bubble.
///
/// Assistant messages sit on the left in `surfaceMuted` without an avatar; the owner's
/// messages sit on the right in `userBubble` with inverted text. See `docs/design.md`,
/// "Screens and components → Chat".
///
/// A reply that just completed pops in whole: scale and opacity on a short
/// spring, opacity only under Reduce Motion. History never pops.
public struct MessageBubble: View {

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var popped = false

    private let message: ChatMessage
    private let popsIn: Bool
    private let onPopped: () -> Void

    public init(_ message: ChatMessage, popsIn: Bool = false, onPopped: @escaping () -> Void = {}) {
        self.message = message
        self.popsIn = popsIn
        self.onPopped = onPopped
    }

    public var body: some View {
        ChatBubbleLane(trailing: message.role.isOwner) {
            bubble
        }
        .scaleEffect(popsIn && !popped && !reduceMotion ? 0.85 : 1)
        .opacity(popsIn && !popped ? 0 : 1)
        .onAppear {
            guard popsIn, !popped else { return }
            withAnimation(.spring(duration: 0.35)) { popped = true }
            onPopped()
        }
        .accessibilityElement(children: .combine)
    }

    private var bubble: some View {
        content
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

    /// Assistant bubbles render Markdown blocks, lists included; the owner's
    /// stay a single run of inline text.
    @ViewBuilder
    private var content: some View {
        if message.role.isOwner {
            MarkdownBlocksView(
                content: message.text,
                lists: false,
                foreground: foregroundColor,
                codeForeground: nil
            )
        } else {
            MarkdownBlocksView(content: message.text, foreground: foregroundColor)
        }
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
