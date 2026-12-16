import MaxKit
import SwiftUI

/// The feed page's content inside the Mac page frame
/// (`docs/mac-design.md` step 6): finished scheduled work, newest
/// first, grouped by day under the activity timeline's headers, each
/// post row in the activity-row pattern — the bare 40 pt status icon, the
/// title, a one-line result and the finish time — in the page column.
/// Task 662 makes it a post row for the data the engine sends today:
/// time and ellipsis at the title's right, the result, a Discuss
/// capsule; no image or heart, because a feed item carries neither.
/// The frame supplies the title and the ellipsis Refresh.
///
/// The prompt card (task 659) leads the page where the engine lists
/// `feed_generate`. The session and the row words come from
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
                FeedPromptCard(session: session)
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
                action: MaxStateAction(title: "Go to Schedules", isRunning: false, perform: onOpenSchedules),
                hero: .emptyWonder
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
                    time: activityRowTimeText(item.finishedAt, calendar: calendar, locale: locale),
                    session: session
                ) {
                    onOpenConversation(row.conversationID, row.runID)
                }
                if item.id != day.items.last?.id {
                    Divider().overlay(MaxTheme.ColorToken.separator.color)
                }
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}

/// The bare monochrome icon of a Mac feed or idea row: an 18 pt glyph in
/// the 40 pt column, with its status dot badged at the glyph's corner.
struct MacRowIcon: View {
    let icon: MaxIcon
    var ink: MaxTheme.ColorToken = .textPrimary
    var statusDot: MaxTheme.ColorToken? = nil

    var body: some View {
        MaxRowIcon(icon: icon, ink: ink, statusDot: statusDot, glyphSize: MaxTheme.Spacing.tileIconSize)
    }
}

/// One post row: the bare clock icon marked by the run's status dot, the
/// title (two lines) with the finish time and an ellipsis menu at
/// its right, the result under it (four lines, as on the iPhone)
/// and a Discuss capsule opening the run's home chat — the row's
/// click and right click do the same. The full summary stays in
/// the accessibility label, so VoiceOver loses nothing.
private struct MacFeedRow: View {
    let row: FeedRowModel
    let time: String
    let session: FeedSession
    let onOpen: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            MacRowIcon(icon: row.icon, statusDot: row.statusDot)
            VStack(alignment: .leading, spacing: 6) {
                Button(action: onOpen) {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            MaxTheme.verbatim(row.title, style: .rowTitle)
                                .lineLimit(2)
                            Spacer(minLength: 0)
                            MaxTheme.verbatim(time, style: .caption)
                        }
                        if !row.subtitle.isEmpty {
                            MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                                .lineLimit(4)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.maxPlain)
                .accessibilityLabel(Text(verbatim: "\(row.title), \(row.subtitle), \(row.meta)"))
                .accessibilityHint(Text("Opens the chat"))
                .accessibilityIdentifier("feed-row")
                Button("Discuss", action: onOpen)
                    .buttonStyle(MacSecondaryButtonStyle())
                    .accessibilityIdentifier("feed-discuss")
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if case .picture(let pictureID) = feedRowThumbnail(for: row) {
                FeedPicture(imageID: pictureID, session: session)
                    .frame(width: 56, height: 56)
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            menu
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .contentShape(Rectangle())
        .maxRowHover()
        .contextMenu {
            Button("Discuss", action: onOpen)
                .accessibilityIdentifier("feed-row-discuss")
        }
    }

    /// The post's ellipsis menu at the title's right: Discuss, the
    /// one action the existing data supports.
    private var menu: some View {
        Menu {
            Button("Discuss", action: onOpen)
                .accessibilityIdentifier("feed-menu-discuss")
        } label: {
            MaxIcon.more.view(size: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: 28, height: 28)
                .contentShape(Rectangle())
        }
        .menuIndicator(.hidden)
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text("Discuss"))
        .accessibilityIdentifier("feed-row-menu")
    }
}
