import SwiftUI
import MaxKit

/// Ideas: Max's suggestions as 56 pt lightbulb tiles with a two-line
/// title and the why under it, separated by full-width dividers. Each row
/// carries trailing "Do it" and "Dismiss" capsules; "Do it" accepts and
/// the root view switches to what was created. "New ideas" beside the
/// title asks Max for a fresh batch.
///
/// The top chrome comes from the root view, and it hides the navigation
/// bar, so the refresh action sits in the header instead of a toolbar.
struct IdeasScreen: View {

    @Bindable var session: IdeasSession
    let onAccepted: (AcceptedIdea) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                header
                if let failure = session.failure, !session.ideas.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .background(MaxTheme.ColorToken.background.color)
        .refreshable { await session.load() }
        .task { await session.load() }
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            MaxTheme.text("Ideas", style: .screenTitle)
            Spacer(minLength: 0)
            Button {
                Task { await session.refresh() }
            } label: {
                HStack(spacing: 8) {
                    if session.isRefreshing {
                        ProgressView()
                    }
                    MaxTheme.text("New ideas", style: .namePill, color: .textPrimary)
                }
                .padding(.horizontal, 16)
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .disabled(session.isRefreshing)
            .accessibilityLabel("New ideas")
        }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .accessibilityLabel("Loading ideas")
        } else if let failure = session.failure, session.ideas.isEmpty {
            MaxStateView(
                icon: .alert, title: "Couldn’t load ideas", failure: failure, action: retry
            )
        } else if session.ideas.isEmpty {
            MaxStateView(
                icon: .ideas, title: "No ideas yet",
                message: "Max suggests ideas from your goals. Tap New ideas to get some now.",
                action: nil
            )
        } else {
            VStack(spacing: 0) {
                ForEach(session.ideas) { idea in
                    IdeaRow(
                        row: ideaRowModel(idea),
                        isDisabled: session.actingIdeaID != nil,
                        onAccept: { accept(idea) },
                        onDismiss: { Task { await session.dismiss(idea) } }
                    )
                    if idea.id != session.ideas.last?.id {
                        RowDivider()
                    }
                }
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    private func accept(_ idea: Idea) {
        Task {
            if let accepted = await session.accept(idea) {
                onAccepted(accepted)
            }
        }
    }
}

/// One idea row: the lightbulb tile, the title, the why, and the trailing
/// "Do it" and "Dismiss" capsules.
struct IdeaRow: View {

    let row: IdeaRowModel
    let isDisabled: Bool
    let onAccept: () -> Void
    let onDismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            RowTile(icon: row.icon, tint: .textSecondary)
            VStack(alignment: .leading, spacing: 6) {
                MaxTheme.verbatim(row.title, style: .rowTitle)
                    .lineLimit(2)
                MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                    .lineLimit(4)
            }
            Spacer(minLength: 0)
            VStack(alignment: .trailing, spacing: 8) {
                capsule(
                    title: "Do it",
                    fill: .userBubble,
                    ink: .background,
                    label: "Do it: \(row.title)",
                    action: onAccept
                )
                capsule(
                    title: "Dismiss",
                    fill: .surfaceMuted,
                    ink: .textPrimary,
                    label: "Dismiss: \(row.title)",
                    action: onDismiss
                )
            }
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }

    private func capsule(
        title: LocalizedStringResource,
        fill: MaxTheme.ColorToken,
        ink: MaxTheme.ColorToken,
        label: LocalizedStringResource,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            MaxTheme.text(title, style: .namePill, color: ink)
            .padding(.horizontal, 16)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .background(fill.color, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .disabled(isDisabled)
        .accessibilityLabel(Text(label))
    }
}
