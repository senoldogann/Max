import SwiftUI

/// The activity column: what Max did, newest first, with a 56 pt tinted icon circle per row.
///
/// Every row opens something: a row waiting on an approval opens that approval
/// through `onOpenApproval`, and every other row opens its conversation through
/// `onOpenConversation`. Pull to refresh asks the engine again; the screen has no
/// toolbar button because the iOS profile sheet has no navigation stack to show one.
public struct ActivityScreen: View {
    @Bindable private var session: ActivitySession
    private let onOpenApproval: (String) -> Void
    private let onOpenConversation: (String) -> Void

    public init(
        session: ActivitySession,
        onOpenApproval: @escaping (String) -> Void,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.onOpenApproval = onOpenApproval
        self.onOpenConversation = onOpenConversation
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
                        ActivityRow(
                            item: item,
                            onOpenApproval: onOpenApproval,
                            onOpenConversation: onOpenConversation
                        )
                        Divider().overlay(MaxTheme.ColorToken.separator.color)
                    }
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        // Pull to refresh. A failure keeps the rows it had and the error line
        // on screen, so the owner can pull again.
        .refreshable {
            await session.load()
        }
        #if os(macOS)
            // The Mac has a window toolbar to put a button in; the iOS profile
            // sheet has no navigation stack, so there pull-to-refresh is the way.
            .toolbar {
                Button {
                    Task { await session.load() }
                } label: {
                    Label {
                        Text("Refresh", bundle: .module)
                    } icon: {
                        Image(systemName: "arrow.clockwise")
                    }
                }
                .disabled(session.isLoading)
            }
        #endif
        // Reloads on every appearance, not only the first: a row left from an
        // earlier visit could still say a run waits, and open an approval the
        // owner already answered.
        .task {
            await session.load()
        }
    }

    private func errorLine(_ text: String) -> some View {
        MaxTheme.verbatim(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, MaxTheme.Spacing.listRowVertical)
            .textSelection(.enabled)
    }

    private var emptyLine: some View {
        MaxTheme.text(localized("Nothing yet. Ask Max something."), style: .rowSubtitle)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }
}

/// One timeline row: the tinted icon circle, what Max did, the chat title and
/// the time.
///
/// Every row is a button: a row carrying an approval id opens that approval,
/// every other row opens its conversation.
private struct ActivityRow: View {
    let item: ActivityItem
    let onOpenApproval: (String) -> Void
    let onOpenConversation: (String) -> Void

    var body: some View {
        if let approvalID = item.approvalID {
            Button {
                onOpenApproval(approvalID)
            } label: {
                rowContent
            }
            .buttonStyle(.plain)
            .accessibilityHint(Text(localized("Opens the approval")))
        } else {
            Button {
                onOpenConversation(item.conversationID)
            } label: {
                rowContent
            }
            .buttonStyle(.plain)
            .accessibilityHint(
                Text(
                    String(
                        localized: LocalizedStringResource(
                            "Opens the conversation", table: activityActionsTable, bundle: .module
                        )
                    )
                )
            )
        }
    }

    private var rowContent: some View {
        let style = activityRowStyle(for: item.kind)
        let timeText = relativeTimeText(item.time, now: .now, calendar: .current, locale: .current)
        let detailText = secondText
        return HStack(alignment: .top, spacing: 12) {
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
                MaxTheme.verbatim(rowTitleText, style: .rowTitle)
                if !detailText.isEmpty {
                    // A long approval summary stays whole for VoiceOver; the row shows two lines.
                    MaxTheme.verbatim(detailText, style: .rowSubtitle)
                        .lineLimit(2)
                }
                MaxTheme.verbatim(timeText, style: .caption)
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText(timeText: timeText))
    }

    /// What Max did, in words; the chat's own title sits under it.
    private var rowTitleText: String {
        activityActionTitleText(for: item, locale: .current)
    }

    /// The chat title under the action words, else the row's detail.
    private var secondText: String {
        activitySecondaryText(for: item, locale: .current)
            ?? activityDetailText(for: item, locale: .current)
    }

    /// The row read as one sentence, so a screen reader does not stop on the glyph.
    /// The parts are already localized or dynamic, so the sentence itself is verbatim.
    private func accessibilityText(timeText: String) -> Text {
        let suffix = secondText.isEmpty ? "" : ", \(secondText)"
        return Text(verbatim: "\(kindLabel(item.kind)), \(rowTitleText)\(suffix), \(timeText)")
    }

    private func kindLabel(_ kind: ActivityKind) -> String {
        switch kind {
        case .chat: return String(localized: "Chat", bundle: .module)
        case .scheduled: return String(localized: "Scheduled work", bundle: .module)
        case .interrupted: return String(localized: "Interrupted", bundle: .module)
        case .failed: return String(localized: "Failed", bundle: .module)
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
                ActivityScreen(session: session, onOpenApproval: { _ in }, onOpenConversation: { _ in })
            } else {
                ProgressView()
            }
        }
        .task {
            guard let baseURL = URL(string: "http://127.0.0.1:8770") else { return }
            session = ActivitySession(
                client: MaxClient(
                    baseURL: baseURL, deviceToken: "preview", session: .shared,
                    diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
                ),
                limit: 20
            )
        }
    }
}
