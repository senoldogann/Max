import SwiftUI

/// The Schedules screen: the schedules from maxd, each with an on/off switch
/// and a menu for how risky actions run and delete; a tap opens it in the
/// editor, and the plus at the top right opens the same editor empty. It is
/// the only way to add one (task 596): the list no longer ends with a create
/// row, and the empty state no longer carries its own button. With no
/// schedules the screen says what schedules are for. See `docs/design/profile.md`,
/// "Screens and components → Profile sheet".
public struct SchedulesScreen: View {
    /// Whether the screen names itself. A host that already names it
    /// (the iOS profile segment bar) embeds it without the title; the
    /// Mac page frame names it, gives it the wider page column and
    /// carries the create plus in its title row (`docs/mac-design.md`
    /// step 5).
    private enum Title {
        case shown
        case embedded
        case framed
    }

    @Bindable private var session: SchedulesSession
    private let title: Title
    /// The Mac page frame's create plus, where the frame carries it:
    /// setting it opens the create sheet, and the sheet's dismissal
    /// clears it. Nil where the screen's own header carries the plus.
    private let createPresented: Binding<Bool>?
    /// Opens one conversation in Chat: a schedule editor's "Open chat"
    /// for its home chat (task 567). Nil where the host has no chat to
    /// open, and the editor then offers none.
    private let onOpenConversation: ((String) -> Void)?
    /// Set by a host that draws the add control in its own bar (the iPhone
    /// profile sheet, level with its close circle): true opens the empty
    /// editor once and is set back to false. Nil where the screen draws
    /// its own plus.
    private let createRequest: Binding<Bool>?
    @State private var editor: ScheduleEditorTarget?
    @State private var deletingSchedule: Schedule?

    /// The add control's VoiceOver label, for a host that draws the plus in
    /// its own bar, so both places read the same words.
    public static var createLabel: String { String(localized: "Create a schedule", table: "Shared", bundle: .module) }

    public init(
        session: SchedulesSession, onOpenConversation: ((String) -> Void)? = nil
    ) {
        self.session = session
        self.title = .shown
        self.createPresented = nil
        self.onOpenConversation = onOpenConversation
        self.createRequest = nil
    }

    /// The screen without its large "Schedules" title and without its own
    /// plus, for a host that already names the segment and draws the add
    /// control in its own bar; it starts right under that bar.
    public init(
        embeddedSession session: SchedulesSession,
        createRequest: Binding<Bool>,
        onOpenConversation: ((String) -> Void)? = nil
    ) {
        self.session = session
        self.title = .embedded
        self.createPresented = nil
        self.onOpenConversation = onOpenConversation
        self.createRequest = createRequest
    }

    /// The screen inside the Mac page frame: no title or header of its
    /// own, the page column, and the frame's plus opening the create
    /// sheet through `createPresented`.
    public init(
        framedSession session: SchedulesSession,
        onOpenConversation: ((String) -> Void)? = nil,
        createPresented: Binding<Bool>
    ) {
        self.session = session
        self.title = .framed
        self.createPresented = createPresented
        self.onOpenConversation = onOpenConversation
        self.createRequest = nil
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if title == .shown {
                    header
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
            .padding(
                .top, title == .shown ? MaxTheme.Spacing.screenMargin : MaxTheme.Spacing.listRowVertical
            )
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
            .readableColumn(
                width: title == .framed
                    ? MaxTheme.Spacing.pageColumnWidth
                    : MaxReadableColumn.width
            )
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .refreshable { await session.load() }
        // Keyed on the session, so a reconnect's fresh session loads its
        // rows instead of leaving the empty state until a pull to refresh
        // (task 304). An unchanged session still loads once.
        .task(id: ObjectIdentifier(session)) { await session.loadIfStale(now: .now) }
        // The Mac page frame's plus asks for the create sheet here,
        // where the editor state lives.
        .onChange(of: createPresented?.wrappedValue ?? false) { _, presented in
            if presented {
                editor = .new
            }
        }
        // An embedding host's plus asks the same way and is reset at once.
        .onChange(of: createRequest?.wrappedValue ?? false) { _, requested in
            guard requested else { return }
            editor = .new
            createRequest?.wrappedValue = false
        }
        .sheet(item: $editor, onDismiss: editorDismissed) { target in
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
            Text(localized("Delete this schedule?", table: "Schedules")),
            isPresented: deleteConfirmationPresented,
            titleVisibility: .visible,
            presenting: deletingSchedule
        ) { schedule in
            Button(role: .destructive) {
                Task { _ = await session.delete(schedule) }
            } label: {
                Text("Delete", tableName: "Shared", bundle: .module)
            }
            .accessibilityIdentifier("schedule-delete-confirm")
            Button(role: .cancel) {} label: { Text("Cancel", tableName: "Shared", bundle: .module) }
        } message: { schedule in
            Text(localized("“\(activityPromptTitle(schedule.prompt))” will be deleted.", table: "Shared"))
        }
    }

    /// The editor sheet closed: clear its failure line, and the page
    /// frame's create request with it, so the plus can ask again.
    private func editorDismissed() {
        session.clearSheetFailure()
        createPresented?.wrappedValue = false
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
                .accessibilityLabel(Text(localized("Loading schedules", table: "Schedules")))
        } else if let failure = session.failure, session.schedules.isEmpty {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load schedules", table: "Schedules"), failure: failure,
                action: retry
            )
        } else if session.schedules.isEmpty {
            SchedulesEmptyState()
        } else {
            rows
        }
    }

    /// The screen's top line where it names itself (the Mac schedules page):
    /// the title and the one way to add a schedule, a plus at the trailing
    /// end. Embedded in the iPhone profile sheet, the sheet draws that plus
    /// in its own top bar, level with the close circle (owner, 2026-12-15).
    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            MaxTheme.text(localized("Schedules", table: "Shared"), style: .screenTitle)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 8)
            Button {
                editor = .new
            } label: {
                MaxIcon.plus.view(size: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 32, height: 32)
                    .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                    .frame(
                        width: MaxTheme.Spacing.minTouchTarget,
                        height: MaxTheme.Spacing.minTouchTarget
                    )
                    .contentShape(Circle())
            }
            .buttonStyle(.maxPlain)
            .accessibilityLabel(Text(localized("Create a schedule", table: "Shared")))
            .accessibilityIdentifier("schedules-create")
        }
        .padding(.bottom, MaxTheme.Spacing.sectionGap)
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
                MaxTheme.text(localized("Pause all schedules", table: "Schedules"), style: .rowTitle)
                if session.holdPaused == true {
                    MaxTheme.text(
                        localized("No schedule will start. Tasks already running keep going.", table: "Schedules"),
                        style: .caption
                    )
                    .fixedSize(horizontal: false, vertical: true)
                }
                if let failure = session.holdFailure {
                    MaxTheme.verbatim(failure, style: .caption, color: .destructiveText)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(isOn: holdBinding) {
                Text(localized("Pause all schedules", table: "Schedules"))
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
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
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

/// The screen with no schedules: the clock in a muted circle and one
/// sentence on what schedules are for. The add control stays the header's
/// plus, so the empty screen offers one entry point, not two.
private struct SchedulesEmptyState: View {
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
            MaxTheme.text(localized("Max can do things for you on a schedule.", table: "Schedules"), style: .rowTitle)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 16)
        }
        .frame(maxWidth: 300)
        .frame(maxWidth: .infinity)
        .padding(.top, MaxTheme.Spacing.sectionGap)
        .accessibilityElement(children: .contain)
    }
}
