import MaxKit
import SwiftUI

/// The ideas column: Max's suggestions from the owner's goals, following
/// `docs/design.md` "Ideas / Feed": a 56 pt illustration tile, a two-line
/// title and a subtitle, separated by full-width dividers.
///
/// The session and the row words come from the shared MaxKit layer
/// (`IdeasSession`, `ideaRowModel`). A schedule idea also shows its prompt
/// and its cron in words. Accepting a chat idea opens the new conversation
/// in Chat; accepting a schedule idea says it was saved paused for review
/// and offers to open Schedules.
struct MacIdeasScreen: View {
    @Bindable private var session: IdeasSession
    private var onOpenConversation: (String) -> Void
    private var onOpenSchedules: () -> Void
    @Environment(\.locale) private var locale
    /// True after a schedule idea was accepted, until the notice is dismissed.
    @State private var savedScheduleNote = false

    init(
        session: IdeasSession,
        onOpenConversation: @escaping (String) -> Void,
        onOpenSchedules: @escaping () -> Void
    ) {
        self.session = session
        self.onOpenConversation = onOpenConversation
        self.onOpenSchedules = onOpenSchedules
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                MaxTheme.text("Ideas", style: .screenTitle)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                if savedScheduleNote {
                    savedNotice
                }
                if let failure = session.failure, !session.ideas.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                content
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .toolbar {
            Button("New ideas", systemImage: "arrow.clockwise") {
                Task { await session.refresh() }
            }
            .disabled(session.isRefreshing || session.isLoading)
        }
        .task {
            if !session.hasLoaded {
                await session.load()
            }
        }
    }

    /// The notice after a schedule idea was accepted: the engine saves it
    /// disabled, so the owner reviews it in Schedules before it can run.
    private var savedNotice: some View {
        HStack(spacing: 12) {
            MaxTheme.text("Saved paused for review.", style: .rowSubtitle)
            Spacer(minLength: 0)
            Button("Open Schedules") {
                savedScheduleNote = false
                onOpenSchedules()
            }
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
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
        } else {
            ForEach(session.ideas) { idea in
                MacIdeaRow(
                    row: ideaRowModel(idea),
                    schedulePreview: scheduleIdeaPreview(idea, locale: locale),
                    isBusy: session.actingIdeaID != nil,
                    onAccept: { accept(idea) },
                    onDismiss: { Task { _ = await session.dismiss(idea) } }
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

    private func accept(_ idea: Idea) {
        Task {
            guard let accepted = await session.accept(idea) else { return }
            switch accepted {
            case .chat(let conversationID, _):
                onOpenConversation(conversationID)
            case .schedule:
                savedScheduleNote = true
            }
        }
    }
}

/// One idea row: the lightbulb tile, the title, the why, and for a schedule
/// idea its prompt and cron in words, with Accept and Dismiss.
private struct MacIdeaRow: View {
    let row: IdeaRowModel
    let schedulePreview: String?
    let isBusy: Bool
    let onAccept: () -> Void
    let onDismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            MacRowTile(icon: row.icon, tint: .textSecondary)
            VStack(alignment: .leading, spacing: 6) {
                MaxTheme.verbatim(row.title, style: .rowTitle)
                    .lineLimit(2)
                MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                    .lineLimit(4)
                if let schedulePreview {
                    MaxTheme.verbatim(schedulePreview, style: .caption)
                }
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            VStack(spacing: 8) {
                Button("Accept", action: onAccept)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(isBusy)
                Button("Dismiss", action: onDismiss)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(isBusy)
            }
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }
}

/// A schedule idea's prompt and its cron in words; nil for a chat idea.
private func scheduleIdeaPreview(_ idea: Idea, locale: Locale) -> String? {
    guard idea.kind == .schedule else { return nil }
    return "\(idea.prompt) · \(cronSubtitle(idea.cron, locale: locale))"
}
