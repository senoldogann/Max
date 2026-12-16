import MaxKit
import SwiftUI

/// The feed page's content inside the Mac page frame
/// (`docs/mac-design.md` step 6): finished scheduled work, newest
/// first, grouped by day under the activity timeline's headers, each
/// post row in the activity-row pattern — the 40 pt status tile, the
/// title, a one-line result and the finish time — in the page column.
/// The frame supplies the title and the ellipsis Refresh.
///
/// There is no feed prompt to lead with yet: the engine stores no
/// prompt and offers no generate, so the page shows no prompt card
/// rather than a dead one. The session and the row words come from
/// the shared MaxKit layer (`FeedSession`, `feedRowModel`). Selecting
/// a row opens its home chat in Chat, scrolled to that run (task 567).
/// The feed reloads each time it is shown.
struct MacFeedScreen: View {
    @Bindable private var session: FeedSession
    private var onOpenConversation: (String, String?) -> Void
    private var onOpenSchedules: () -> Void
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar

    init(
        session: FeedSession,
        onOpenConversation: @escaping (String, String?) -> Void,
        onOpenSchedules: @escaping () -> Void
    ) {
        self.session = session
        self.onOpenConversation = onOpenConversation
        self.onOpenSchedules = onOpenSchedules
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if let failure = session.failure, !session.items.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
                }
                content
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .readableColumn(width: MaxTheme.Spacing.pageColumnWidth)
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task {
            await session.load()
        }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity)
                .accessibilityLabel(Text("Loading feed"))
        } else if let failure = session.failure, session.items.isEmpty {
            MaxStateView(
                icon: .alert, title: "Couldn’t load the feed", failure: failure, action: retry
            )
        } else if session.items.isEmpty && session.hasLoaded {
            MaxStateView(
                icon: .feed, title: "Nothing finished yet",
                message: "When a schedule runs, its result shows up here.",
                action: MaxStateAction(title: "Go to Schedules", isRunning: false, perform: onOpenSchedules)
            )
            .accessibilityIdentifier("feed-empty")
        } else {
            days
        }
    }

    /// The posts under one header per calendar day, as the activity
    /// timeline groups its rows; the first header sits close under
    /// the frame's title, later ones leave a section's air.
    private var days: some View {
        let groups = maxDayGroups(session.items, calendar: calendar) { $0.finishedAt }
        return ForEach(groups) { day in
            MaxTheme.verbatim(
                activityDayTitle(day.start, now: .now, calendar: calendar, locale: locale),
                style: .rowTitle
            )
            .accessibilityAddTraits(.isHeader)
            .padding(.top, day.id == groups.first?.id ? 8 : 24)
            .padding(.bottom, 8)
            ForEach(day.items) { item in
                let row = feedRowModel(item, now: .now, calendar: calendar, locale: locale)
                MacFeedRow(
                    row: row,
                    time: activityRowTimeText(item.finishedAt, calendar: calendar, locale: locale)
                ) {
                    onOpenConversation(row.conversationID, row.runID)
                }
                Divider().overlay(MaxTheme.ColorToken.separator.color)
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}

/// The rounded tile behind a feed or idea row's glyph: 40 pt with an 18 pt
/// glyph, the Mac size of the iPhone's 56 pt tile.
struct MacRowTile: View {
    let icon: MaxIcon
    let tint: MaxTheme.ColorToken

    var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.tileIconSize, height: MaxTheme.Spacing.tileIconSize)
            .foregroundStyle(tint.color)
            .frame(width: 40, height: 40)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.rowHover, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}

/// One post row in the activity-row pattern: the clock tile tinted
/// by the run's status, the title with the finish time beside it,
/// and the one-line result under it. The full summary stays in the
/// row's accessibility label, so VoiceOver loses nothing to the
/// single line.
private struct MacFeedRow: View {
    let row: FeedRowModel
    let time: String
    let onOpen: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                MacRowTile(icon: row.icon, tint: row.tint)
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
            .contentShape(Rectangle())
            .maxRowHover(wholeRow: true)
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: "\(row.title), \(row.subtitle), \(row.meta)"))
        .accessibilityHint(Text("Opens the chat"))
        .accessibilityIdentifier("feed-row")
    }
}
