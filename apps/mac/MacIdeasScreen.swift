import MaxKit
import SwiftUI

/// The ideas page's content inside the Mac page frame
/// (`docs/mac-design.md` step 6): Max's suggestions from the owner's
/// goals, grouped by the day they were made under the activity
/// timeline's headers, each row in the activity-row pattern — the
/// 40 pt bare icon, the title, a one-line why and the time — in the page
/// column. The frame supplies the title, the "New ideas" pill beside
/// it and the ellipsis Refresh.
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
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar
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
                MaxTheme.text("Things Max could do for you, based on your goals.", style: .rowSubtitle)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                if let failure = session.inlineFailure {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                content
                IdeaStarterCards(onOpen: { onStart($0.prompt) })
                    .padding(.top, MaxTheme.Spacing.sectionGap)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .readableColumn(width: MaxTheme.Spacing.pageColumnWidth)
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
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
            days
        }
    }

    /// The ideas under one header per calendar day, as the activity
    /// timeline groups its rows; the engine's order stands within a
    /// day, and a day whose ideas arrive apart still forms one group.
    private var days: some View {
        let groups = maxDayGroups(session.ideas, calendar: calendar) { $0.createdAt }
        return ForEach(groups) { day in
            MaxTheme.verbatim(
                activityDayTitle(day.start, now: .now, calendar: calendar, locale: locale),
                style: .rowTitle
            )
            .accessibilityAddTraits(.isHeader)
            .padding(.top, day.id == groups.first?.id ? 8 : 24)
            .padding(.bottom, 8)
            ForEach(day.items) { idea in
                MacIdeaRow(
                    row: ideaRowModel(idea),
                    time: activityRowTimeText(idea.createdAt, calendar: calendar, locale: locale),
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

/// One idea row in the activity-row pattern: the bare icon, the title
/// with the time beside it and the one-line why under it, as one
/// plain button over the whole row. A right click, or a VoiceOver
/// action, hides the idea; the accessibility label keeps the whole
/// why the single line truncates.
private struct MacIdeaRow: View {
    let row: IdeaRowModel
    let time: String
    let isBusy: Bool
    let onOpen: () -> Void
    let onHide: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                MacRowIcon(icon: row.icon, ink: row.ink, statusDot: row.statusDot)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        MaxTheme.verbatim(row.title, style: .rowTitle)
                            .lineLimit(1)
                        Spacer(minLength: 0)
                        MaxTheme.verbatim(time, style: .caption)
                    }
                    MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            .maxRowHover(wholeRow: true)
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
