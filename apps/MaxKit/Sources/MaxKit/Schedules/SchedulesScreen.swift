import SwiftUI

/// The Schedules screen: the schedules from maxd, each with an on/off switch
/// and a menu for how risky actions run and delete; a tap opens it in the
/// editor, and "Create a schedule" opens the same editor empty. With no
/// schedules it says what schedules are for and offers Create. See
/// `docs/design.md`, "Screens and components → Profile sheet".
public struct SchedulesScreen: View {
    /// Whether the screen names itself. A host that already names it
    /// (the iOS profile segment bar) embeds it without the title.
    private enum Title {
        case shown
        case embedded
    }

    @Bindable private var session: SchedulesSession
    private let title: Title
    /// Opens one conversation in Chat: a schedule editor's "Open chat"
    /// for its home chat (task 567). Nil where the host has no chat to
    /// open, and the editor then offers none.
    private let onOpenConversation: ((String) -> Void)?
    @State private var editor: ScheduleEditorTarget?
    @State private var deletingSchedule: Schedule?

    public init(
        session: SchedulesSession, onOpenConversation: ((String) -> Void)? = nil
    ) {
        self.session = session
        self.title = .shown
        self.onOpenConversation = onOpenConversation
    }

    /// The screen without its large "Schedules" title, for a host that
    /// already names the segment; it starts right under the host's own bar.
    public init(
        embeddedSession session: SchedulesSession,
        onOpenConversation: ((String) -> Void)? = nil
    ) {
        self.session = session
        self.title = .embedded
        self.onOpenConversation = onOpenConversation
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
                // Only beside rows to hold, or while a hold is on and
                // there is no other way to release it.
                if let holdPaused = session.holdPaused, holdPaused || !session.schedules.isEmpty {
                    holdRow
                }
                // A hold that could not be read leaves no switch to show
                // its reason on, so the reason stands on its own instead
                // of disappearing with the switch.
                if let failure = session.holdFailure, session.holdPaused == nil {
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
        // Keyed on the session, so a reconnect's fresh session loads its
        // rows instead of leaving the empty state until a pull to refresh
        // (task 304). An unchanged session still loads once.
        .task(id: ObjectIdentifier(session)) { await session.loadIfStale(now: .now) }
        .sheet(item: $editor, onDismiss: session.clearSheetFailure) { target in
            ScheduleEditorSheet(
                session: session, schedule: target.schedule,
                onOpenChat: onOpenConversation.map { open in
                    { conversationID in
                        editor = nil
                        open(conversationID)
                    }
                }
            )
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
            SchedulesEmptyState { editor = .new }
        } else {
            rows
            createRow
        }
    }

    /// "Pause all schedules": the scheduler-wide hold, above the rows it
    /// holds. On stops new starts only; a task already running keeps
    /// going (Stop everything is the way to end those).
    private var holdRow: some View {
        HStack(alignment: .center, spacing: 12) {
            MaxIcon.clockThree.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(localized("Pause all schedules"), style: .rowTitle)
                if session.holdPaused == true {
                    MaxTheme.text(
                        localized("No schedule will start. Tasks already running keep going."),
                        style: .caption
                    )
                    .fixedSize(horizontal: false, vertical: true)
                }
                if let failure = session.holdFailure {
                    MaxTheme.verbatim(failure, style: .caption, color: .destructive)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(isOn: holdBinding) {
                Text(localized("Pause all schedules"))
            }
            .toggleStyle(.maxSwitch)
            .labelsHidden()
            .disabled(session.isHoldChanging)
            .accessibilityIdentifier("schedules-pause-all")
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }

    /// The hold switch; flipping it asks the session to pause or resume
    /// every schedule at once.
    private var holdBinding: Binding<Bool> {
        Binding(
            get: { session.holdPaused ?? false },
            set: { isOn in
                if isOn != (session.holdPaused ?? false) {
                    Task { await session.setHoldPaused(isOn) }
                }
            }
        )
    }

    private var rows: some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            ForEach(session.schedules) { schedule in
                ScheduleRow(
                    schedule: schedule,
                    now: .now,
                    onEdit: { editor = .edit(schedule) },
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
            editor = .new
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

/// What the editor sheet opens on: a new schedule or a stored one.
private enum ScheduleEditorTarget: Identifiable {
    case new
    case edit(Schedule)

    var id: String {
        switch self {
        case .new: return "new"
        case .edit(let schedule): return schedule.id
        }
    }

    var schedule: Schedule? {
        switch self {
        case .new: return nil
        case .edit(let schedule): return schedule
        }
    }
}

/// The screen with no schedules: the clock in a muted circle, one sentence
/// on what schedules are for, and Create as the one main action.
private struct SchedulesEmptyState: View {
    let create: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            MaxIcon.clockThree.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: 64, height: 64)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(localized("Max can do things for you on a schedule."), style: .rowTitle)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 16)
            Button(action: create) {
                Text(localized("Create a schedule"))
            }
            .buttonStyle(MaxPrimaryCapsuleStyle())
            .padding(.top, 20)
        }
        .frame(maxWidth: 300)
        .frame(maxWidth: .infinity)
        .padding(.top, MaxTheme.Spacing.sectionGap)
        .accessibilityElement(children: .contain)
    }
}
