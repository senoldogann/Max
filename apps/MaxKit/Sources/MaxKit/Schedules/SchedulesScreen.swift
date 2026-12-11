import SwiftUI

/// The Schedules screen: the schedules from maxd, pause, resume, how risky
/// actions run and delete in each row's menu, and "Create a schedule". See
/// `docs/design.md`, "Screens and components → Profile sheet" for the glyphs.
public struct SchedulesScreen: View {
    /// Whether the screen names itself. A host that already names it
    /// (the iOS profile segment bar) embeds it without the title.
    private enum Title {
        case shown
        case embedded
    }

    @Bindable private var session: SchedulesSession
    private let title: Title
    @State private var showCreate = false
    @State private var deletingSchedule: Schedule?

    public init(session: SchedulesSession) {
        self.session = session
        self.title = .shown
    }

    /// The screen without its large "Schedules" title, for a host that
    /// already names the segment; it starts right under the host's own bar.
    public init(embeddedSession session: SchedulesSession) {
        self.session = session
        self.title = .embedded
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if title == .shown {
                    MaxTheme.text(localized("Schedules"), style: .screenTitle)
                        .accessibilityAddTraits(.isHeader)
                        .padding(.bottom, MaxTheme.Spacing.sectionGap)
                }
                if let failure = session.failure, !session.schedules.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                        .padding(.bottom, 8)
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, title == .shown ? MaxTheme.Spacing.screenMargin : 0)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
            .readableColumn()
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .refreshable { await session.load() }
        .task { await session.loadIfStale(now: .now) }
        .sheet(isPresented: $showCreate, onDismiss: session.clearSheetFailure) {
            CreateScheduleSheet(session: session)
        }
        .confirmationDialog(
            Text(localized("Delete this schedule?")),
            isPresented: deleteConfirmationPresented,
            titleVisibility: .visible,
            presenting: deletingSchedule
        ) { schedule in
            Button(role: .destructive) {
                Task { _ = await session.delete(schedule) }
            } label: {
                Text("Delete", bundle: .module)
            }
            Button(role: .cancel) {} label: { Text("Cancel", bundle: .module) }
        } message: { schedule in
            Text(localized("“\(activityPromptTitle(schedule.prompt))” will be deleted."))
        }
    }

    private var deleteConfirmationPresented: Binding<Bool> {
        Binding(
            get: { deletingSchedule != nil },
            set: { isPresented in
                if !isPresented { deletingSchedule = nil }
            }
        )
    }

    @ViewBuilder
    private var content: some View {
        // The schedules first: with rows on screen a refresh's `isLoading`
        // is never read, so it cannot redraw the rows twice.
        if session.schedules.isEmpty && session.isLoading {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .padding(.top, MaxTheme.Spacing.sectionGap)
                .accessibilityLabel(Text(localized("Loading schedules")))
        } else if let failure = session.failure, session.schedules.isEmpty {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load schedules"), failure: failure,
                action: retry
            )
        } else if session.schedules.isEmpty {
            MaxStateView(
                icon: .clockThree, title: localized("No schedules yet"),
                message: localized("Set up work you want Max to do on a timetable."),
                action: MaxStateAction(title: localized("Create a schedule"), isRunning: false) {
                    showCreate = true
                }
            )
        } else {
            rows
            createRow
        }
    }

    private var rows: some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            ForEach(session.schedules) { schedule in
                ScheduleRow(
                    schedule: schedule,
                    subtitle: scheduleSubtitle(
                        schedule, goals: session.goals, calendar: Calendar.current,
                        locale: .current
                    ),
                    onEnabled: { enabled in
                        Task { await session.setEnabled(schedule, enabled: enabled) }
                    },
                    onApprovalMode: { mode in
                        Task { await session.setApprovalMode(schedule, mode: mode) }
                    },
                    onDelete: { deletingSchedule = schedule }
                )
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    /// "Create a schedule" as the last row, its plus in the same 40 pt
    /// icon column as the schedule glyphs above it.
    private var createRow: some View {
        Button {
            showCreate = true
        } label: {
            HStack(spacing: 12) {
                MaxIcon.plus.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: MaxTheme.Spacing.rowIconColumn)
                MaxTheme.text(localized("Create a schedule"), style: .body)
                Spacer(minLength: 8)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(localized("Create a schedule")))
    }
}
