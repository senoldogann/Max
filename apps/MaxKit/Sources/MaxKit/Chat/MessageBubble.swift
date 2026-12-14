import SwiftUI

/// One chat bubble.
///
/// Assistant messages sit on the left in `assistantBubble` without an avatar; the owner's
/// messages sit on the right in the chat theme's bubble color. See `docs/design.md`,
/// "Screens and components → Chat".
///
/// A reply that just completed pops in whole: scale and opacity on a short
/// spring, opacity only under Reduce Motion. History never pops.
public struct MessageBubble: View {

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var popped = false
    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    private let message: ChatMessage
    private let popsIn: Bool
    /// The question the Mac number keys can answer, when this reply holds it;
    /// every other question draws no number.
    private let numberedQuestionID: String?
    private let onChooseQuestion: (AskQuestion, QuestionOption) -> Void
    private let onPopped: () -> Void

    public init(
        _ message: ChatMessage,
        popsIn: Bool = false,
        numberedQuestionID: String? = nil,
        onChooseQuestion: @escaping (AskQuestion, QuestionOption) -> Void = { _, _ in },
        onPopped: @escaping () -> Void = {}
    ) {
        self.message = message
        self.popsIn = popsIn
        self.numberedQuestionID = numberedQuestionID
        self.onChooseQuestion = onChooseQuestion
        self.onPopped = onPopped
    }

    /// Whether the reply draws anything beside its text, and so needs the
    /// whole lane width and separate children for VoiceOver.
    private var hasItems: Bool {
        !message.cardLists.isEmpty || !message.questions.isEmpty
    }

    public var body: some View {
        ChatBubbleLane(trailing: message.role.isOwner, fullWidth: hasItems) {
            bubble
        }
        .scaleEffect(popsIn && !popped && !reduceMotion ? 0.85 : 1)
        .opacity(popsIn && !popped ? 0 : 1)
        .onAppear {
            guard popsIn, !popped else { return }
            withAnimation(.spring(duration: 0.35)) { popped = true }
            onPopped()
        }
        // A card and an option are their own buttons, so a bubble that carries
        // items keeps its children separate; a text-only bubble still reads as
        // one element.
        .accessibilityElement(children: hasItems ? .contain : .combine)
    }

    private var bubble: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !message.text.isEmpty {
                content.accessibilityLabel(spokenText)
            }
            ForEach(message.cardLists) { list in
                CardsBlock(list)
            }
            ForEach(message.questions) { question in
                QuestionBlock(
                    question,
                    showsNumberHints: question.id == numberedQuestionID
                ) { option in
                    onChooseQuestion(question, option)
                }
            }
        }
        // The lane already caps a text bubble at 88% of the column, so only a
        // bubble with items takes the whole width they need.
        .frame(maxWidth: hasItems ? .infinity : nil, alignment: .leading)
        .multilineTextAlignment(.leading)
        .textSelection(.enabled)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 12)
        .background(
            backgroundColor,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
        )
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
    /// skips this body. `onPopped` is left out: the screen builds a new
    /// closure on every body, and what it does depends only on the
    /// message's id.
    public nonisolated static func == (lhs: MessageBubble, rhs: MessageBubble) -> Bool {
        lhs.message == rhs.message && lhs.popsIn == rhs.popsIn
            && lhs.numberedQuestionID == rhs.numberedQuestionID
    }
}
