import SwiftUI

/// One question under a reply (docs/rich-replies.md, v1.3).
///
/// The sentence, then its choices as full-width rows. A tap sends the option's
/// label as the owner's next message; once the transcript holds that answer the
/// card folds to one line and the rows are gone, not dimmed.
public struct QuestionBlock: View {

    private let question: AskQuestion
    /// Whether the rows draw their number on the Mac: only the newest question
    /// still waiting for an answer shows them, so a keystroke never answers an
    /// older card in the history.
    private let showsNumberHints: Bool
    private let onChoose: (QuestionOption) -> Void

    public init(
        _ question: AskQuestion,
        showsNumberHints: Bool = false,
        onChoose: @escaping (QuestionOption) -> Void
    ) {
        self.question = question
        self.showsNumberHints = showsNumberHints
        self.onChoose = onChoose
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let answer = question.answer {
                answeredRow(answer)
            } else {
                Text(question.question)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(question.options.enumerated()), id: \.element.id) { index, option in
                    Button {
                        onChoose(option)
                    } label: {
                        row(option, index: index)
                    }
                    .buttonStyle(.plain)
                    // A button is already one element; its label replaces the
                    // row's texts, so VoiceOver reads one option at a time.
                    .accessibilityLabel(Text(spoken(option, index: index)))
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text(containerLabel))
    }

    private func row(_ option: QuestionOption, index: Int) -> some View {
        HStack(alignment: .top, spacing: 10) {
            if drawsNumbers {
                Text(option.id)
                    .font(MaxTheme.TextStyle.caption.font)
                    .monospacedDigit()
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                    .frame(minWidth: 14, alignment: .leading)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(option.label)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .fixedSize(horizontal: false, vertical: true)
                if !option.description.isEmpty {
                    Text(option.description)
                        .font(MaxTheme.TextStyle.caption.font)
                        .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.assistantBubble.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        // Dashed, not solid: a row asks rather than opens, unlike a card.
        .overlay(
            RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                .stroke(
                    MaxTheme.ColorToken.controlStroke.color,
                    style: StrokeStyle(lineWidth: 1, dash: [4])
                )
        )
        .contentShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
    }

    /// The folded card: a check mark and the answer, with no rows left to read.
    private func answeredRow(_ answer: String) -> some View {
        HStack(spacing: 6) {
            MaxIcon.check.view(size: MaxTheme.Spacing.captionIconSize)
                .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                .accessibilityHidden(true)
            Text(String(localized: "Answer: \(answer)", table: "ChatQuestions", bundle: .module))
                .font(MaxTheme.TextStyle.rowTitle.font)
                .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 2)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            Text(String(localized: "Answer, \(answer)", table: "ChatQuestions", bundle: .module))
        )
    }

    private var drawsNumbers: Bool {
        #if os(macOS)
        showsNumberHints
        #else
        true
        #endif
    }

    private var containerLabel: String {
        String(
            localized: "Question, \(question.options.count) options",
            table: "ChatQuestions",
            bundle: .module
        )
    }

    /// "Option 1 of 3, label", then the description when it has one.
    private func spoken(_ option: QuestionOption, index: Int) -> String {
        var parts = [
            String(
                localized: "Option \(index + 1) of \(question.options.count), \(option.label)",
                table: "ChatQuestions",
                bundle: .module
            )
        ]
        if !option.description.isEmpty { parts.append(option.description) }
        return parts.joined(separator: ", ")
    }
}

extension QuestionBlock: Equatable {
    /// Rows compare by what they draw; `onChoose` depends only on the question,
    /// like `MessageBubble`'s `onPopped`.
    public nonisolated static func == (lhs: QuestionBlock, rhs: QuestionBlock) -> Bool {
        lhs.question == rhs.question && lhs.showsNumberHints == rhs.showsNumberHints
    }
}
