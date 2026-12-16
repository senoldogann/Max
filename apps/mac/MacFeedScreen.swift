import MaxKit
import SwiftUI

/// The feed column: finished scheduled work, newest first, following
/// `docs/design/feed.md` "Ideas / Feed" at Mac size: a 40 pt tile, a two-line
/// title and a subtitle, separated by dividers, in the readable column.
///
/// The session and the row words come from the shared MaxKit layer
/// (`FeedSession`, `feedRowModel`). Selecting a row opens its home chat
/// in Chat, scrolled to that run (task 567). The feed reloads each time
/// it is shown, so it needs no refresh button.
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
                MaxTheme.text("Feed", style: .screenTitle)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                if let failure = session.failure, !session.items.isEmpty {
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
            ForEach(session.items) { item in
                let row = feedRowModel(item, now: .now, calendar: calendar, locale: locale)
                MacFeedRow(row: row) {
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

/// One feed row: the clock tile tinted by the run's status, the title, the
/// summary, and the relative finish time.
private struct MacFeedRow: View {
    let row: FeedRowModel
    let onOpen: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                MacRowTile(icon: row.icon, tint: row.tint)
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.verbatim(row.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                        .lineLimit(4)
                    MaxTheme.verbatim(row.meta, style: .caption)
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityElement(children: .combine)
    }
}
