import SwiftUI

/// One chat bubble.
///
/// Assistant messages sit on the left in `assistantBubble` without an avatar; the owner's
/// messages sit on the right in the chat theme's bubble color. See `docs/design.md`,
/// "Screens and components → Chat".
///
/// A reply that just completed pops in whole: scale and opacity on a short
/// spring, opacity only under Reduce Motion. History never pops.
///
/// A long press on an assistant reply offers the whole reply as text or
/// Markdown, the share sheet and reading it aloud; the screen owns the
/// speaking through the session.
public struct MessageBubble: View {

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var popped = false
    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    private let message: ChatMessage
    private let popsIn: Bool
    /// Whether a reply is being read aloud right now; the menu's speak
    /// item stops it instead of starting it.
    private let isSpeakingReadAloud: Bool
    private let onToggleReadAloud: (ChatMessage) -> Void
    private let onPopped: () -> Void

    public init(
        _ message: ChatMessage,
        popsIn: Bool = false,
        isSpeakingReadAloud: Bool,
        onToggleReadAloud: @escaping (ChatMessage) -> Void,
        onPopped: @escaping () -> Void = {}
    ) {
        self.message = message
        self.popsIn = popsIn
        self.isSpeakingReadAloud = isSpeakingReadAloud
        self.onToggleReadAloud = onToggleReadAloud
        self.onPopped = onPopped
    }

    public var body: some View {
        ChatBubbleLane(trailing: message.role.isOwner, fullWidth: !message.cardLists.isEmpty) {
            bubble
        }
        .scaleEffect(popsIn && !popped && !reduceMotion ? 0.85 : 1)
        .opacity(popsIn && !popped ? 0 : 1)
        .onAppear {
            guard popsIn, !popped else { return }
            withAnimation(.spring(duration: 0.35)) { popped = true }
            onPopped()
        }
        // A card is its own button, so a bubble that carries cards keeps its
        // children separate; a text-only bubble still reads as one element.
        .accessibilityElement(children: message.cardLists.isEmpty ? .combine : .contain)
    }

    private var bubble: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !message.text.isEmpty {
                content.accessibilityLabel(spokenText)
            }
            ForEach(message.cardLists) { list in
                CardsBlock(list)
            }
        }
        // The lane already caps a text bubble at 88% of the column, so only a
        // bubble with cards takes the whole width the cards need.
        .frame(maxWidth: message.cardLists.isEmpty ? nil : .infinity, alignment: .leading)
        .multilineTextAlignment(.leading)
        .textSelection(.enabled)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 12)
        .background(
            backgroundColor,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
        )
        .contextMenu { replyMenu }
    }

    /// What a long press on a reply offers: the whole reply as plain text
    /// or as Markdown, the share sheet, and reading it aloud. Only a reply
    /// with text has the menu; the owner's bubbles keep the system's
    /// selection editing.
    @ViewBuilder
    private var replyMenu: some View {
        if !message.role.isOwner && !message.text.isEmpty {
            Button(String(localized: "Copy text", bundle: .module)) {
                copyToClipboard(spokenText)
            }
            Button(String(localized: "Copy Markdown", bundle: .module)) {
                copyToClipboard(message.text)
            }
            ShareLink(item: message.text) {
                Text(String(localized: "Share", bundle: .module))
            }
            if isSpeakingReadAloud {
                Button(String(localized: "Stop speaking", bundle: .module)) {
                    onToggleReadAloud(message)
                }
            } else {
                Button(String(localized: "Read Aloud", bundle: .module)) {
                    onToggleReadAloud(message)
                }
            }
        }
    }

    /// Assistant bubbles render Markdown blocks: lists, tasks, quotes,
    /// tables, code, rules and headings, every heading at `rowTitle` so a
    /// reply never outgrows its text. The owner's stay a single run of
    /// inline text.
    @ViewBuilder
    private var content: some View {
        if message.role.isOwner {
            MarkdownBlocksView(
                content: message.text,
                lists: false,
                foreground: foregroundColor,
                codeForeground: nil,
                linkColor: linkColor
            )
        } else {
            MarkdownBlocksView(
                content: message.text,
                headingScale: .bubble,
                foreground: foregroundColor,
                // The code face marks inline code; textSecondary would miss
                // 4.5:1 on the light assistant bubble.
                codeForeground: nil,
                linkColor: linkColor
            )
        }
    }

    private var backgroundColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.userBubble)
            : MaxTheme.ColorToken.assistantBubble.color
    }

    private var foregroundColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.onUserBubble)
            : MaxTheme.TextStyle.body.colorToken.color
    }

    /// Links take the chat theme's accent, except on the owner's bubble,
    /// where the bubble's own text color is the readable one.
    private var linkColor: Color {
        message.role.isOwner
            ? Color(pair: appearance.tokens.onUserBubble)
            : Color(pair: appearance.tokens.accent)
    }

    /// VoiceOver says who spoke before it reads the text. A reply is read
    /// without its Markdown marks, and a table row by row with each cell's
    /// column, from the same cache as the rendering.
    private var spokenText: String {
        if message.text.isEmpty {
            return ""
        }
        return message.role.isOwner
            ? String(localized: "You: \(message.text)", bundle: .module)
            : MarkdownRenderCache.spokenText(for: message.text)
    }

}

extension MessageBubble: Equatable {
    /// Bubbles compare by what they draw, so a transcript change elsewhere
    /// skips this body. The closures are left out: the screen builds new
    /// ones on every body, and what they do depends only on the message.
    public nonisolated static func == (lhs: MessageBubble, rhs: MessageBubble) -> Bool {
        lhs.message == rhs.message && lhs.popsIn == rhs.popsIn
            && lhs.isSpeakingReadAloud == rhs.isSpeakingReadAloud
    }
}
