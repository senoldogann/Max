import SwiftUI
import MaxKit

/// The feed: finished scheduled work, newest first, as bare clock icons
/// with a status dot, a two-line title, the summary and the relative
/// finish time, separated by full-width dividers. Tapping a row opens its
/// conversation in Chat, scrolled to that run (task 567); pulling refreshes.
///
/// The top chrome comes from the root view.
struct FeedScreen: View {

    @Bindable var session: FeedSession
    let onOpenConversation: (String, String?) -> Void

    var body: some View {
        MaxScreenScroll(refresh: { await session.load() }) {
            MaxScreenHeader(title: "Feed")
            FeedPromptCard(session: session)
            if let failure = session.failure, !session.items.isEmpty {
                MaxInlineError(message: failure, action: retry)
            }
            content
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
                .accessibilityLabel("Loading the feed")
        } else if let failure = session.failure, session.items.isEmpty {
            MaxStateView(
                icon: .alert, title: "Couldn’t load the feed", failure: failure, action: retry
            )
        } else if session.items.isEmpty {
            MaxStateView(
                icon: .feed, title: "Nothing finished yet",
                message: "When a schedule runs, its result shows up here.", action: nil,
                hero: .emptyWonder
            )
            .accessibilityIdentifier("feed-empty")
        } else {
            LazyVStack(spacing: 0) {
                ForEach(session.items) { item in
                    FeedRow(
                        row: feedRowModel(item, now: .now, calendar: .current, locale: .current),
                        session: session,
                        onOpen: { onOpenConversation(item.conversationID, item.id) }
                    )
                    if item.id != session.items.last?.id {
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
}

/// One feed row: the clock icon with its status dot, the title, the summary and
/// the relative finish time.
struct FeedRow: View {

    let row: FeedRowModel
    let session: FeedSession
    let onOpen: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                RowIcon(icon: row.icon, statusDot: row.statusDot)
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.verbatim(row.title, style: .rowTitle)
                        .lineLimit(2)
                    if !row.subtitle.isEmpty {
                        MaxTheme.verbatim(row.subtitle, style: .rowSubtitle)
                            .lineLimit(4)
                    }
                    MaxTheme.verbatim(row.meta, style: .caption)
                }
                Spacer(minLength: 0)
                if case .picture(let pictureID) = feedRowThumbnail(for: row) {
                    FeedPicture(imageID: pictureID, session: session)
                        .frame(width: 56, height: 56)
                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel)
        .accessibilityIdentifier("feed-row")
    }

    private var accessibilityLabel: String {
        let summary = row.subtitle.isEmpty ? "" : ". \(row.subtitle)"
        return "\(row.title)\(summary). \(row.meta)"
    }
}
