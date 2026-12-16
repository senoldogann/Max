import SwiftUI

/// The feed prompt card (task 659), shared by the iPhone and Mac feed
/// screens: the stored prompt in a field, Save beside it while it is
/// edited, and Generate, which saves first and starts a run whose
/// finished post tops the feed. Draws nothing until the session has
/// read the prompt from an engine that lists `feed_generate`.
public struct FeedPromptCard: View {
    @Bindable private var session: FeedSession

    public init(session: FeedSession) {
        self.session = session
    }

    public var body: some View {
        if session.promptAvailable {
            VStack(alignment: .leading, spacing: 10) {
                Text(localized("Feed prompt", table: "Feed"))
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)
                TextField(
                    text: $session.promptDraft,
                    prompt: Text(localized("What should Max write about?", table: "Feed")),
                    axis: .vertical
                ) {
                    Text(localized("Feed prompt", table: "Feed"))
                }
                .lineLimit(1...4)
                .textFieldStyle(.plain)
                .accessibilityIdentifier("feed-prompt-field")
                if let failure = session.promptFailure {
                    MaxTheme.verbatim(failure, style: .caption)
                        .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                        .accessibilityIdentifier("feed-prompt-error")
                }
                HStack(spacing: 8) {
                    if session.promptIsDirty {
                        Button { Task { await session.savePrompt() } } label: {
                            Text(localized("Save", table: "Shared"))
                        }
                        .buttonStyle(MaxSecondaryCapsuleStyle())
                        .disabled(session.isSavingPrompt)
                        .accessibilityIdentifier("feed-prompt-save")
                    }
                    Button { Task { await session.generate() } } label: {
                        if session.isGenerating {
                            Text(localized("Generating…", table: "Feed"))
                        } else {
                            Text(localized("Generate", table: "Feed"))
                        }
                    }
                    .buttonStyle(MaxPrimaryCapsuleStyle())
                    .disabled(
                        !feedCanGenerate(
                            draft: session.promptDraft,
                            isSaving: session.isSavingPrompt,
                            isGenerating: session.isGenerating
                        )
                    )
                    .accessibilityIdentifier("feed-generate")
                    Spacer(minLength: 0)
                }
            }
            .padding(16)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
            .padding(.bottom, MaxTheme.Spacing.listRowVertical)
            .accessibilityIdentifier("feed-prompt-card")
        }
    }
}
