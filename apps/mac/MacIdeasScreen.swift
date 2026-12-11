import MaxKit
import SwiftUI

/// The ideas column: Max's suggestions from the owner's goals, following
/// `docs/design.md` "Ideas / Feed" at Mac size: a 40 pt tile, a two-line
/// title and a subtitle, separated by dividers, in the readable column.
///
/// The session and the row words come from the shared MaxKit layer
/// (`IdeasSession`, `ideaRowModel`). A schedule idea also shows its prompt
/// and its cron in words. Each row's actions sit under its text, Accept
/// first. Accepting a chat idea opens the new conversation in Chat;
/// accepting a schedule idea says it was saved paused and offers Schedules.
struct MacIdeasScreen: View {
    @Bindable private var session: IdeasSession
    private var onOpenConversation: (String) -> Void
    private var onOpenSchedules: () -> Void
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
                MaxTheme.text("Things Max could do for you, based on your goals.", style: .rowSubtitle)
                    .padding(.top, 4)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                if savedScheduleNote {
                    savedNotice
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                if let failure = session.inlineFailure {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                content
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
            .disabled(session.isRefreshing || session.isLoading)
        }
        .task {
            if !session.hasLoaded {
                await session.load()
            }
        }
    }

    /// The notice after a schedule idea was accepted: the engine saves it
    /// paused, so the owner turns it on in Schedules before it can run.
    private var savedNotice: some View {
        HStack(spacing: 10) {
            MaxIcon.check.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.statusGreen.color)
                .accessibilityHidden(true)
            MaxTheme.text("Added to Schedules, paused until you turn it on.", style: .caption)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button("Go to Schedules") {
                savedScheduleNote = false
                onOpenSchedules()
            }
            .buttonStyle(MacSecondaryButtonStyle())
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 12, style: .continuous)
        )
        .accessibilityElement(children: .contain)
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
                    schedule: scheduleIdeaPreview(idea),
                    isBusy: session.actingIdeaID != nil,
                    onAccept: { accept(idea) },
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

    private func accept(_ idea: Idea) {
        Task {
            guard let accepted = await session.accept(idea) else { return }
            switch accepted {
            case .chat(let conversationID, _):
                onOpenConversation(conversationID)
            case .schedule:
                savedScheduleNote = true
            case .unknown:
                break
            }
        }
    }
}

/// What a schedule idea would run. Its time is not shown: the idea's cron
/// is in UTC, so reading it as local time would be hours off.
private struct ScheduleIdeaPreview {
    let prompt: String
}

/// One idea row: the lightbulb tile, the title, the why, for a schedule
/// idea its prompt on its own line, then Accept and Hide.
private struct MacIdeaRow: View {
    let row: IdeaRowModel
    let schedule: ScheduleIdeaPreview?
    let isBusy: Bool
    let onAccept: () -> Void
    let onHide: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            MacRowTile(icon: row.icon, tint: row.tint)
            VStack(alignment: .leading, spacing: 4) {
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.verbatim(row.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                        .lineLimit(4)
                    if let schedule {
                        MaxTheme.verbatim(schedule.prompt, style: .caption)
                            .lineLimit(2)
                    }
                }
                .accessibilityElement(children: .combine)
                HStack(spacing: 8) {
                    Button("Accept", action: onAccept)
                        .buttonStyle(MacPrimaryButtonStyle())
                    Button("Hide", action: onHide)
                        .buttonStyle(MacSecondaryButtonStyle())
                }
                .disabled(isBusy)
                .padding(.top, 6)
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }
}

/// A schedule idea's prompt; nil for a chat idea.
private func scheduleIdeaPreview(_ idea: Idea) -> ScheduleIdeaPreview? {
    guard idea.kind == .schedule else { return nil }
    return ScheduleIdeaPreview(prompt: idea.prompt)
}
