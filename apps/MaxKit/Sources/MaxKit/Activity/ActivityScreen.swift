import SwiftUI

/// The activity column: what Max did, newest first, under "Today",
/// "Yesterday" and date headers, with a tinted icon circle per row
/// (44 pt, and 40 pt on the Mac page, the Feed tile's column).
///
/// Every row opens something: a row waiting on an approval opens that approval
/// through `onOpenApproval`, and every other row opens its run sheet (task
/// 539), which links on to the conversation through `onOpenConversation`.
/// Pull to refresh asks the engine again; the iOS profile sheet has
/// no navigation stack for a toolbar button, and inside the Mac page
/// frame the frame's ellipsis holds Refresh instead.
public struct ActivityScreen: View {
    /// Whether the screen names itself. A host that already names it
    /// (the iOS profile segment bar) embeds it without the title; the
    /// Mac page frame names it and gives it the wider page column, so
    /// the framed screen starts at its day headers
    /// (`docs/mac-design.md` step 6).
    private enum Title {
        case shown
        case embedded
        case framed
    }

    @Bindable private var session: ActivitySession
    @State private var selectedRun: ActivityItem?
    private let title: Title
    /// False when a host scrolls for it (the Mac inspector's Activity
    /// segment, under its schedules summary): the timeline then draws
    /// in the host's scroll view instead of nesting its own.
    private let scrolls: Bool
    private let onOpenApproval: (String) -> Void
    private let onOpenConversation: (String) -> Void

    /// The screen under its large "Activity" title, as a window column.
    public init(
        session: ActivitySession,
        onOpenApproval: @escaping (String) -> Void,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.title = .shown
        self.scrolls = true
        self.onOpenApproval = onOpenApproval
        self.onOpenConversation = onOpenConversation
    }

    /// The screen inside the Mac page frame: no title or toolbar of
    /// its own (the frame's ellipsis holds Refresh), the page column,
    /// two-line row titles over one-line results and the 40 pt
    /// circle, as the timeline page draws them (task 662); the
    /// inspector glance keeps one-line titles and the 44 pt circle.
    public init(
        framedSession session: ActivitySession,
        onOpenApproval: @escaping (String) -> Void,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.title = .framed
        self.scrolls = true
        self.onOpenApproval = onOpenApproval
        self.onOpenConversation = onOpenConversation
    }

    /// The screen without its title, for a host that already names the
    /// segment; it starts right under the host's own bar.
    public init(
        embeddedSession session: ActivitySession,
        scrolls: Bool = true,
        onOpenApproval: @escaping (String) -> Void,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.title = .embedded
        self.scrolls = scrolls
        self.onOpenApproval = onOpenApproval
        self.onOpenConversation = onOpenConversation
    }

    public var body: some View {
        Group {
            if scrolls {
                scrollingBody
            } else {
                stack
            }
        }
        .background(MaxTheme.ColorToken.background.color)
        // Reloads on every appearance, not only the first: a row left from an
        // earlier visit could still say a run waits, and open an approval the
        // owner already answered. Keyed on the session too, so the fresh
        // session a reconnect builds loads once (task 304).
        .task(id: ObjectIdentifier(session)) {
            await session.load()
        }
    }

    private var scrollingBody: some View {
        ScrollView {
            stack
        }
        .scrollEdgeEffectStyle(.soft, for: .top)
        // Pull to refresh. A failure keeps the rows it had and the error line
        // on screen, so the owner can pull again.
        .refreshable {
            await session.load()
        }
        #if os(macOS)
            // The Mac has a window toolbar to put a button in; the iOS profile
            // sheet has no navigation stack, so there pull-to-refresh is the way.
            // Inside the page frame the ellipsis holds Refresh instead, so
            // the framed screen adds no toolbar button of its own.
            .toolbar {
                if title != .framed {
                    Button {
                        Task { await session.load() }
                    } label: {
                        Label {
                            Text("Refresh", tableName: "ActivityActions", bundle: .module)
                        } icon: {
                            Image(systemName: "arrow.clockwise")
                        }
                    }
                    .disabled(session.isLoading)
                    .accessibilityIdentifier("activity-refresh")
                }
            }
        #endif
    }

    private var stack: some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            if title == .shown {
                MaxTheme.text(localized("Activity", table: "Shared"), style: .screenTitle)
                    .accessibilityAddTraits(.isHeader)
                    .padding(.bottom, MaxTheme.Spacing.sectionGap)
            }
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, title == .shown ? MaxTheme.Spacing.screenMargin : 0)
        .padding(.bottom, scrolls ? MaxTheme.Spacing.screenMargin : 0)
        .readableColumn(
            width: title == .framed
                ? MaxTheme.Spacing.pageColumnWidth
                : MaxReadableColumn.width
        )
        .sheet(item: $selectedRun) { item in
            RunSheet(item: item, session: session, onOpenConversation: onOpenConversation)
        }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .padding(.vertical, MaxTheme.Spacing.sectionGap)
                .frame(maxWidth: .infinity)
        } else if let errorText = session.errorText, session.items.isEmpty {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load activity", table: "ActivityActions"),
                failure: errorText, action: retry
            )
        } else if session.items.isEmpty && session.hasLoaded {
            MaxStateView(
                icon: .list, title: localized("No activity yet", table: "ActivityActions"),
                message: localized("What Max does shows up here.", table: "ActivityActions"), action: nil
            )
            .accessibilityIdentifier("activity-empty")
        } else {
            if let errorText = session.errorText {
                MaxInlineError(message: errorText, action: retry)
                    .padding(.bottom, 8)
            }
            days
        }
    }

    /// The rows under one header per calendar day. The first header sits
    /// close under whatever is above it; later ones leave a section's air.
    private var days: some View {
        let now = Date.now
        let groups = activityDays(session.items, calendar: .current)
        return ForEach(groups) { day in
            MaxTheme.verbatim(
                activityDayTitle(day.start, now: now, calendar: .current, locale: .current),
                style: .rowTitle
            )
            .accessibilityAddTraits(.isHeader)
            .padding(.top, day.id == groups.first?.id ? 8 : 24)
            .padding(.bottom, 8)
            ForEach(day.items) { item in
                ActivityRow(
                    item: item,
                    detailLineLimit: title == .framed ? 1 : 2,
                    isPage: title == .framed,
                    onOpenApproval: onOpenApproval,
                    onOpenRun: { selectedRun = item }
                )
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}

/// One timeline row: the tinted icon circle, what was asked with the time
/// beside it, and which chat it came from and what Max did under it.
///
/// Every row is a button: a row carrying an approval id opens that approval,
/// every other row opens its conversation.
private struct ActivityRow: View {
    let item: ActivityItem
    /// Two lines on the phone and in the inspector; one on the Mac
    /// timeline page, the activity-row pattern of step 6 (title,
    /// one-line result, time). VoiceOver still reads the whole line.
    let detailLineLimit: Int
    /// The Mac timeline page, not the inspector glance or the
    /// phone: the title may take two lines there (one elsewhere,
    /// where the column is narrow) and the circle is the page
    /// rows' 40 pt, matching the Feed and Ideas tile column.
    let isPage: Bool
    let onOpenApproval: (String) -> Void
    let onOpenRun: () -> Void

    private var circle: CGFloat {
        isPage ? ActivityRowMetrics.pageCircle : ActivityRowMetrics.circle
    }

    private var glyph: CGFloat { circle / 2 }

    var body: some View {
        if let approvalID = item.approvalID {
            Button {
                onOpenApproval(approvalID)
            } label: {
                rowContent
            }
            .buttonStyle(.plain)
            .contextMenu { openMenuItem }
            .accessibilityHint(Text(localized("Opens the approval", table: "ActivityActions")))
            .accessibilityIdentifier("activity-row-approval")
        } else {
            Button {
                onOpenRun()
            } label: {
                rowContent
            }
            .buttonStyle(.plain)
            .contextMenu { openMenuItem }
            .accessibilityHint(Text(localized("Opens the run", table: "ActivityActions")))
            .accessibilityIdentifier("activity-row")
        }
    }

    /// The right-click menu every Mac page row offers: the row's own
    /// destination, named as the click's hint names it.
    @ViewBuilder
    private var openMenuItem: some View {
        if let approvalID = item.approvalID {
            Button { onOpenApproval(approvalID) } label: {
                Text(localized("Opens the approval", table: "ActivityActions"))
            }
            .accessibilityIdentifier("activity-row-open")
        } else {
            Button(action: onOpenRun) { Text(localized("Opens the run", table: "ActivityActions")) }
                .accessibilityIdentifier("activity-row-open")
        }
    }

    private var rowContent: some View {
        let style = activityRowStyle(for: item.kind)
        let timeText = activityRowTimeText(item.time, calendar: .current, locale: .current)
        let detailText = secondText
        return HStack(alignment: .top, spacing: 12) {
            style.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: glyph, height: glyph)
                .foregroundStyle(style.tint.color)
                .frame(width: circle, height: circle)
                .background(style.fill.color.opacity(style.fillOpacity), in: Circle())
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    MaxTheme.verbatim(rowTitleText, style: .rowTitle)
                        .lineLimit(isPage ? 2 : 1)
                    Spacer(minLength: 0)
                    MaxTheme.verbatim(timeText, style: .caption)
                }
                if !detailText.isEmpty {
                    // A long approval summary stays whole for VoiceOver; the row shows two lines.
                    MaxTheme.verbatim(detailText, style: .rowSubtitle)
                        .lineLimit(detailLineLimit)
                }
                if let refusalText {
                    // The last refused step, quiet under what Max did,
                    // like the resolved card's caption in the chat.
                    MaxTheme.verbatim(refusalText, style: .caption, color: .textSecondary)
                        .lineLimit(2)
                }
            }
            // Centers a one-line row on its circle; a taller row starts level with it.
            .frame(maxWidth: .infinity, minHeight: circle, alignment: .leading)
        }
        .padding(.vertical, ActivityRowMetrics.vertical)
        .contentShape(Rectangle())
        .maxRowHover()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText(timeText: timeText))
    }

    /// What was asked, so two runs in one chat read differently.
    private var rowTitleText: String {
        activityTitleText(for: item, locale: .current)
    }

    /// The last step refused in the run, when one was.
    private var refusalText: String? {
        activityRefusalText(for: item, locale: .current)
    }

    /// Which chat it came from and what Max did, else the row's detail.
    private var secondText: String {
        activitySecondaryText(for: item, locale: .current)
            ?? activityDetailText(for: item, locale: .current)
    }

    /// The row read as one sentence, so a screen reader does not stop on the glyph.
    /// It starts with what was asked, the visible title; the parts are already
    /// localized or dynamic, so the sentence itself is verbatim.
    private func accessibilityText(timeText: String) -> Text {
        let suffix = secondText.isEmpty ? "" : ", \(secondText)"
        let refusal = refusalText.map { ", \($0)" } ?? ""
        return Text(verbatim: "\(rowTitleText)\(suffix)\(refusal), \(timeText)")
    }
}

/// The measures of one activity row, from `docs/design/profile.md` "Profile sheet";
/// the Mac page's circle is 40 pt with a 20 pt glyph (task 662).
private enum ActivityRowMetrics {
    static let circle: CGFloat = 44
    static let pageCircle: CGFloat = 40
    static let vertical: CGFloat = 10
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
