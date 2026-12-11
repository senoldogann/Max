import SwiftUI
import MaxKit

/// Ideas: Max's suggestions as 56 pt tiles (a chat or a schedule glyph) with
/// a two-line title and the why under it, separated by full-width dividers.
/// The text runs to the margin; tapping a row opens its sheet with the two
/// actions, and a long press offers the same actions in a menu. "New ideas"
/// beside the title asks Max for a fresh batch, and a placeholder row at the
/// top of the list shows that Max is working on it.
///
/// The top chrome comes from the root view, and it hides the navigation
/// bar, so the refresh action sits in the header instead of a toolbar.
struct IdeasScreen: View {

    @Bindable var session: IdeasSession
    let onAccepted: (AcceptedIdea) -> Void
    @State private var openIdea: Idea?

    var body: some View {
        MaxScreenScroll(refresh: { await session.load() }) {
            MaxScreenHeader(title: "Ideas") {
                NewIdeasButton(isRefreshing: session.isRefreshing, action: refresh)
            }
            if let failure = session.inlineFailure {
                MaxInlineError(message: failure, action: retry)
            }
            content
        }
        .task { await session.loadIfStale(now: .now) }
        .sheet(item: $openIdea) { idea in
            IdeaSheet(
                idea: idea,
                session: session,
                onAccepted: { accepted in
                    openIdea = nil
                    onAccepted(accepted)
                },
                onHidden: { openIdea = nil }
            )
        }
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
                }
            )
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
                    acceptTitle: ideaAcceptTitle(idea.kind),
                    isDisabled: session.actingIdeaID != nil,
                    onOpen: { openIdea = idea },
                    onAccept: { accept(idea) },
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

    private func accept(_ idea: Idea) {
        Task {
            if let accepted = await session.accept(idea) {
                onAccepted(accepted)
            }
        }
    }
}

/// One idea row: the tile, the title and the why, as one button that opens
/// the idea's sheet. A long press, or a VoiceOver action, accepts or hides
/// the idea without opening it.
struct IdeaRow: View {

    let row: IdeaRowModel
    let acceptTitle: LocalizedStringResource
    let isDisabled: Bool
    let onOpen: () -> Void
    let onAccept: () -> Void
    let onHide: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                RowTile(icon: row.icon, tint: row.tint)
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.verbatim(row.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                        .lineLimit(4)
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button(action: onAccept) { Text(acceptTitle) }
                .disabled(isDisabled)
            Button(action: onHide) { Text("Hide") }
                .disabled(isDisabled)
        }
        .accessibilityLabel(Text(verbatim: "\(row.title). \(row.subtitle)"))
        .accessibilityAction(named: Text(acceptTitle), onAccept)
        .accessibilityAction(named: Text("Hide"), onHide)
    }
}

/// "New ideas" beside the screen title: a 36 pt muted capsule inside a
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
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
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
                    width: MaxTheme.Spacing.leadingAvatarSize,
                    height: MaxTheme.Spacing.leadingAvatarSize
                )
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color,
                    in: RoundedRectangle(cornerRadius: 16, style: .continuous)
                )
            MaxTheme.text("Coming up with new ideas…", style: .rowSubtitle)
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .combine)
    }
}
