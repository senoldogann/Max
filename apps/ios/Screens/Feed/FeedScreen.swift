import SwiftUI
import MaxKit

/// The feed: finished scheduled work, newest first, as 56 pt clock tiles
/// tinted by status with a two-line title, the summary and the relative
/// finish time, separated by full-width dividers. Tapping a row opens its
/// conversation in Chat; pulling refreshes.
///
/// The top chrome comes from the root view.
struct FeedScreen: View {

    @Bindable var session: FeedSession
    let onOpenConversation: (String) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.text("Feed", style: .screenTitle)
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

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .accessibilityLabel("Loading the feed")
        } else if let failure = session.failure, session.items.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                MaxTheme.verbatim(failure, style: .body, color: .destructive)
                    .textSelection(.enabled)
                Button("Try again") {
                    Task { await session.load() }
                }
            }
        } else if session.items.isEmpty {
            MaxTheme.text(
                "Finished scheduled work shows up here.",
                style: .rowSubtitle,
                color: .textSecondary
            )
        } else {
            VStack(spacing: 0) {
                ForEach(session.items) { item in
                    FeedRow(
                        row: feedRowModel(item, now: .now, calendar: .current, locale: .current),
                        onOpen: { onOpenConversation(item.conversationID) }
                    )
                    if item.id != session.items.last?.id {
                        RowDivider()
                    }
                }
            }
            if let failure = session.failure {
                MaxTheme.verbatim(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
        }
    }
}

/// One feed row: the status-tinted clock tile, the title, the summary and
/// the relative finish time.
struct FeedRow: View {

    let row: FeedRowModel
    let onOpen: () -> Void

    var body: some View {
        Button(action: onOpen) {
            HStack(alignment: .top, spacing: 12) {
                RowTile(icon: row.icon, tint: row.tint)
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
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel)
    }

    private var accessibilityLabel: String {
        let summary = row.subtitle.isEmpty ? "" : ". \(row.subtitle)"
        return "\(row.title)\(summary). \(row.meta)"
    }
}
