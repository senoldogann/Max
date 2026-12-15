import MaxKit
import SwiftUI

/// The ideas column: Max's suggestions from the owner's goals, following
/// `docs/design/feed.md` "Ideas / Feed" at Mac size: a bare icon in the 40 pt
/// column, a two-line title and a subtitle, separated by dividers, in the readable column.
///
/// The session and the row words come from the shared MaxKit layer
/// (`IdeasSession`, `ideaRowModel`, `ideaComposerText`). Each row is one
/// button: clicking it switches to Chat with the idea in the composer,
/// focused and not sent, and tells maxd the idea was taken so it is not
/// offered again. A right click offers "Hide".
struct MacIdeasScreen: View {
    @Bindable private var session: IdeasSession
    /// Switches to Chat with this text in the composer.
    private var onCompose: (String) -> Void
    /// Opens a new chat with this starter prompt in the composer.
    private var onStart: (String) -> Void

    init(
        session: IdeasSession,
        onCompose: @escaping (String) -> Void,
        onStart: @escaping (String) -> Void
    ) {
        self.session = session
        self.onCompose = onCompose
        self.onStart = onStart
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                MaxTheme.text("Ideas", style: .screenTitle)
                MaxTheme.text("Things Max could do for you, based on your goals.", style: .rowSubtitle)
                    .padding(.top, 4)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                if let failure = session.inlineFailure {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                content
                IdeaStarterCards(onOpen: { onStart($0.prompt) })
                    .padding(.top, MaxTheme.Spacing.sectionGap)
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .readableColumn()
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .toolbar {
            Button("New ideas") {
                Task { await session.refresh() }
            }
            .help("Ask Max for new ideas")
            .accessibilityIdentifier("ideas-new")
            .disabled(session.isRefreshing || session.isLoading)
        }
        .task {
            if !session.hasLoaded {
                await session.load()
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity)
                .accessibilityLabel(Text("Loading ideas"))
        } else if let failure = session.failure, session.ideas.isEmpty {
            MaxStateView(
                icon: .alert, title: "Couldn’t load ideas", failure: failure, action: retry
            )
        } else if session.ideas.isEmpty && session.hasLoaded {
            MaxStateView(
                icon: .ideas, title: "No ideas yet",
                message: "Max suggests ideas from your goals. Click New ideas to get some now.",
                action: nil
            )
            .accessibilityIdentifier("ideas-empty")
        } else {
            ForEach(session.ideas) { idea in
                MacIdeaRow(
                    row: ideaRowModel(idea),
                    isBusy: session.actingIdeaID != nil,
                    onOpen: { compose(idea) },
                    onHide: { Task { _ = await session.dismiss(idea) } }
                )
                Divider().overlay(MaxTheme.ColorToken.separator.color)
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    /// Opens Chat with the idea in the composer, then dismisses the idea in
    /// maxd: dismissing only removes it and keeps it from coming back,
    /// while accepting would start a run or save a schedule.
    private func compose(_ idea: Idea) {
        onCompose(ideaComposerText(idea))
        Task { _ = await session.dismiss(idea) }
    }
}

/// One idea row: the bare icon, the title and the why, as one plain button over
/// the whole row. A right click, or a VoiceOver action, hides the idea.
private struct MacIdeaRow: View {
    let row: IdeaRowModel
    let isBusy: Bool
    let onOpen: () -> Void
    let onHide: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                MacRowIcon(icon: row.icon, ink: row.ink, statusDot: row.statusDot)
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.verbatim(row.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                        .lineLimit(4)
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button("Hide", action: onHide)
                .disabled(isBusy)
                .accessibilityIdentifier("idea-hide")
        }
        .accessibilityLabel(Text(verbatim: ideaAccessibilityLabel(row)))
        .accessibilityHint(Text("Opens the chat with this idea"))
        .accessibilityAction(named: Text("Hide"), onHide)
        .accessibilityIdentifier("idea-row")
    }
}
