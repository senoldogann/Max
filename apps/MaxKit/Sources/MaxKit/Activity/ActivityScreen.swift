import SwiftUI

/// The activity column: what Max did, newest first, with a 56 pt tinted icon circle per row.
public struct ActivityScreen: View {
    @Bindable private var session: ActivitySession

    public init(session: ActivitySession) {
        self.session = session
    }

    public var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if let errorText = session.errorText {
                    errorLine(errorText)
                }
                if session.isLoading && !session.hasLoaded {
                    ProgressView()
                        .padding(.vertical, MaxTheme.Spacing.sectionGap)
                        .frame(maxWidth: .infinity)
                } else if session.items.isEmpty && session.hasLoaded {
                    emptyLine
                } else {
                    ForEach(session.items) { item in
                        ActivityRow(item: item)
                        Divider().overlay(MaxTheme.ColorToken.separator.color)
                    }
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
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

    private func errorLine(_ text: String) -> some View {
        MaxTheme.text(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, MaxTheme.Spacing.listRowVertical)
            .textSelection(.enabled)
    }

    private var emptyLine: some View {
        MaxTheme.text("Nothing yet. Ask Max something.", style: .rowSubtitle)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }
}

/// One timeline row: the tinted icon circle, the title, the detail and the time.
private struct ActivityRow: View {
    let item: ActivityItem

    var body: some View {
        let style = activityRowStyle(for: item.kind)
        let timeText = relativeTimeText(item.time, now: .now, calendar: .current)
        HStack(alignment: .top, spacing: 12) {
            ZStack {
                Circle()
                    .fill(style.tint.color.opacity(MaxTheme.Spacing.sectionDotOpacity))
                style.icon.image
                    .foregroundStyle(style.tint.color)
            }
            .frame(
                width: MaxTheme.Spacing.leadingAvatarSize,
                height: MaxTheme.Spacing.leadingAvatarSize
            )
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.text(item.title, style: .rowTitle)
                if !item.detail.isEmpty {
                    MaxTheme.text(item.detail, style: .rowSubtitle)
                }
                MaxTheme.text(timeText, style: .caption)
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText(timeText: timeText))
    }

    /// The row read as one sentence, so a screen reader does not stop on the glyph.
    private func accessibilityText(timeText: String) -> Text {
        let detail = item.detail.isEmpty ? "" : ", \(item.detail)"
        return Text("\(kindLabel(item.kind)), \(item.title)\(detail), \(timeText)")
    }

    private func kindLabel(_ kind: ActivityKind) -> String {
        switch kind {
        case .chat: return "Chat"
        case .scheduled: return "Scheduled work"
        case .interrupted: return "Interrupted"
        case .failed: return "Failed"
        }
    }
}

#Preview {
    ActivityPreview()
}

/// A preview shows the empty state: the session needs a real maxd for rows, and
/// its initializer runs on the main actor, so the preview builds it in a task.
private struct ActivityPreview: View {
    @State private var session: ActivitySession?

    var body: some View {
        Group {
            if let session {
                ActivityScreen(session: session)
            } else {
                ProgressView()
            }
        }
        .task {
            guard let baseURL = URL(string: "http://127.0.0.1:8770") else { return }
            session = ActivitySession(
                client: MaxClient(baseURL: baseURL, deviceToken: "preview", session: .shared),
                limit: 20
            )
        }
    }
}
