import MaxKit
import SwiftUI

/// The feed column: finished scheduled work, newest first, following
/// `docs/design.md` "Ideas / Feed": a 56 pt illustration tile, a two-line
/// title and a subtitle, separated by full-width dividers.
///
/// The session and the row words come from the shared MaxKit layer
/// (`FeedSession`, `feedRowModel`). Selecting a row opens its conversation
/// in Chat.
struct MacFeedScreen: View {
    @Bindable private var session: FeedSession
    private var onOpenConversation: (String) -> Void
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar

    init(session: FeedSession, onOpenConversation: @escaping (String) -> Void) {
        self.session = session
        self.onOpenConversation = onOpenConversation
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                MaxTheme.text("Feed", style: .screenTitle)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
                content
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .toolbar {
            Button("Refresh", systemImage: "arrow.clockwise") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
        }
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
                .accessibilityLabel(Text("Loading feed"))
        } else if let failure = session.failure, session.items.isEmpty {
            MacListFailure(text: failure) {
                Task { await session.load() }
            }
        } else if session.items.isEmpty && session.hasLoaded {
            MaxTheme.text("Finished scheduled work shows up here.", style: .rowSubtitle)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        } else {
            ForEach(session.items) { item in
                let row = feedRowModel(item, now: .now, calendar: calendar, locale: locale)
                MacFeedRow(row: row) {
                    onOpenConversation(row.conversationID)
                }
                Divider().overlay(MaxTheme.ColorToken.separator.color)
            }
            if let failure = session.failure {
                MaxTheme.verbatim(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
        }
    }
}

/// A list screen's failure with nothing to show: the message and Try again.
struct MacListFailure: View {
    let text: String
    let onRetry: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.verbatim(text, style: .body, color: .destructive)
                .textSelection(.enabled)
            Button("Try again", action: onRetry)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The 56 pt rounded tile behind a feed or idea row's glyph.
struct MacRowTile: View {
    let icon: MaxIcon
    let tint: MaxTheme.ColorToken

    var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(tint.color)
            .frame(
                width: MaxTheme.Spacing.leadingAvatarSize,
                height: MaxTheme.Spacing.leadingAvatarSize
            )
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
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
                VStack(alignment: .leading, spacing: 6) {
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
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
    }
}
