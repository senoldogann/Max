import SwiftUI
import MaxKit

/// Ideas: Max's suggestions with an emoji or a bare chat or schedule icon,
/// a two-line title and the why under it, separated by full-width dividers.
/// The text runs to the margin. Tapping a row switches to the chat with the
/// idea in the composer, focused and not sent, and tells maxd the idea was
/// taken so it is not offered again; a long press offers "Hide". "New ideas"
/// beside the title asks Max for a fresh batch, and a placeholder row at the
/// top of the list shows that Max is working on it.
///
/// The top chrome comes from the root view, and it hides the navigation
/// bar, so the refresh action sits in the header instead of a toolbar.
struct IdeasScreen: View {

    @Bindable var session: IdeasSession
    /// Switches to the chat with this text in the composer.
    let onCompose: (String) -> Void
    /// Opens a new chat with this starter prompt in the composer.
    let onStart: (String) -> Void

    var body: some View {
        MaxScreenScroll(refresh: { await session.load() }) {
            MaxScreenHeader(title: "Ideas") {
                NewIdeasButton(isRefreshing: session.isRefreshing, action: refresh)
                    .accessibilityIdentifier("ideas-new")
            }
            if let failure = session.inlineFailure {
                MaxInlineError(message: failure, action: retry)
            }
            content
            IdeaStarterCards(onOpen: { onStart($0.prompt) })
        }
        .task { await session.loadIfStale(now: .now) }
    }

    @ViewBuilder
    private var content: some View {
        // `hasLoaded` first: once loaded, a refresh's `isLoading` is never
        // read, so it cannot redraw the rows twice.
        if !session.hasLoaded && session.isLoading {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .accessibilityLabel("Loading ideas")
        } else if session.ideas.isEmpty && session.isRefreshing {
            IdeasRefreshingRow()
        } else if let failure = session.failure, session.ideas.isEmpty {
            MaxStateView(
                icon: .alert, title: "Couldn’t load ideas", failure: failure, action: retry
            )
        } else if session.ideas.isEmpty {
            MaxStateView(
                icon: .ideas, title: "No ideas yet",
                message: "Max suggests ideas from your goals. Tap New ideas to get some now.",
                action: MaxStateAction(title: "New ideas", isRunning: session.isRefreshing) {
                    refresh()
                },
                hero: .emptyWonder
            )
            .accessibilityIdentifier("ideas-empty")
        } else {
            rows
        }
    }

    private var rows: some View {
        LazyVStack(spacing: 0) {
            if session.isRefreshing {
                IdeasRefreshingRow()
                RowDivider()
            }
            ForEach(session.ideas) { idea in
                IdeaRow(
                    row: ideaRowModel(idea),
                    isDisabled: session.actingIdeaID != nil,
                    onOpen: { compose(idea) },
                    onHide: { Task { await session.dismiss(idea) } }
                )
                if idea.id != session.ideas.last?.id {
                    RowDivider()
                }
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    private func refresh() {
        Task { await session.refresh() }
    }

    /// Opens the chat with the idea in the composer, then dismisses the idea
    /// in maxd: dismissing only removes it and keeps it from coming back,
    /// while accepting would start a run or save a schedule.
    private func compose(_ idea: Idea) {
        onCompose(ideaComposerText(idea))
        Task { await session.dismiss(idea) }
    }
}

/// One idea row: the glyph, the title and the why, as one button over the
/// whole row that starts the idea in the chat composer. A long press, or a
/// VoiceOver action, hides the idea instead.
struct IdeaRow: View {

    let row: IdeaRowModel
    let isDisabled: Bool
    let onOpen: () -> Void
    let onHide: () -> Void

    var body: some View {
        VStack {
            openButton
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(row.glyphContainerIdentifier)
    }

    private var openButton: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                MaxRowIcon(idea: row)
                VStack(alignment: .leading, spacing: 6) {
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
            Button(action: onHide) { Text("Hide") }
                .disabled(isDisabled)
                .accessibilityIdentifier("idea-hide")
        }
        .accessibilityLabel(Text(verbatim: ideaAccessibilityLabel(row)))
        .accessibilityHint(Text("Opens the chat with this idea"))
        .accessibilityAction(named: Text("Hide"), onHide)
        .accessibilityIdentifier("idea-row")
    }
}

/// "New ideas" beside the screen title: a 36 pt glass capsule inside a
/// 44 pt touch target, with a spinner in place of its glyph while Max works.
struct NewIdeasButton: View {

    let isRefreshing: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                ZStack {
                    MaxIcon.refresh.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .opacity(isRefreshing ? 0 : 1)
                    if isRefreshing {
                        ProgressView().controlSize(.mini)
                    }
                }
                .accessibilityHidden(true)
                MaxTheme.text("New ideas", style: .namePill, color: .textPrimary)
            }
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .padding(.horizontal, 14)
            .frame(minHeight: 36)
            .maxGlassSurface(Capsule(), fill: .surfaceMuted)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(isRefreshing)
    }
}

/// The placeholder at the top of the list while Max comes up with new ideas.
struct IdeasRefreshingRow: View {

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            ProgressView()
                .frame(
                    width: MaxTheme.Spacing.rowIconColumn,
                    height: MaxTheme.Spacing.rowIconColumn
                )
            MaxTheme.text("Coming up with new ideas…", style: .rowSubtitle)
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .combine)
    }
}
