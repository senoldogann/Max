import SwiftUI

/// The sheet for creating or editing a schedule, in the owner's words.
///
/// A top-aligned page on `groupedBackground` under a navigation bar with
/// Cancel (leading) and Create or Save (trailing, off until the draft can
/// be saved); the centered title heads the page and wraps. The first card is what Max should do, focused when a new
/// schedule opens; the second is when, in plain choices. The cron, the
/// time zone (this device's, silently), the goal link and the Mac-screen
/// check are never asked: `ScheduleDraft` works them out.
struct ScheduleEditorSheet: View {
    let session: SchedulesSession
    /// The schedule being edited, or nil for a new one.
    let schedule: Schedule?
    /// Opens the schedule's home chat (task 567); nil where the host
    /// has no chat to open.
    let onOpenChat: ((String) -> Void)?

    @Environment(\.dismiss) private var dismiss
    @State private var draft: ScheduleDraft
    @State private var saving = false
    @State private var historySchedule: Schedule?
    @FocusState private var promptFocused: Bool

    init(
        session: SchedulesSession, schedule: Schedule?,
        onOpenChat: ((String) -> Void)?
    ) {
        self.session = session
        self.schedule = schedule
        self.onOpenChat = onOpenChat
        let start: ScheduleDraft
        if let schedule {
            start = .editing(schedule, now: .now, calendar: .current)
        } else {
            start = .new(now: .now, calendar: .current)
        }
        _draft = State(initialValue: start)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: MaxTheme.Spacing.settingsSectionGap) {
                    // The title heads the page, not the bar: between Cancel
                    // and Save an inline bar title truncates ("Zamanlamayı
                    // düze…"), and at larger Dynamic Type sizes the bar
                    // cannot grow. Here it wraps instead.
                    MaxTheme.text(title, style: .sheetTitle)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .center)
                        .accessibilityAddTraits(.isHeader)
                    promptCard
                    activeCard
                    ScheduleTimingCard(draft: $draft, timeZone: timeZone)
                    runActions
                    openChatButton
                    notes
                }
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .padding(MaxTheme.Spacing.screenMargin)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(MaxTheme.ColorToken.groupedBackground.color)
            #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { toolbar }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
        .presentationDetents([.large])
        .sheet(item: $historySchedule) { schedule in
            ScheduleRunHistorySheet(session: session, schedule: schedule)
        }
        .interactiveDismissDisabled(saving)
        .onAppear {
            if schedule == nil { promptFocused = true }
        }
        #if os(macOS)
            .frame(width: 480, height: 600)
        #endif
    }

    private var title: LocalizedStringResource {
        schedule == nil ? localized("New schedule", table: "Schedules") : localized("Edit schedule", table: "Schedules")
    }

    /// The zone this schedule's times are read and written in: its own for a
    /// stored one, so the row and the editor name the same hour, and this
    /// device's for a new one (task 306). A stored zone this build cannot
    /// read falls back to this device's.
    private var timeZone: TimeZone {
        schedule.flatMap(scheduleTimeZone) ?? .current
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button {
                dismiss()
            } label: {
                Text("Cancel", tableName: "Shared", bundle: .module)
            }
            .maxPointerCursor()
            .disabled(saving)
        }
        ToolbarItem(placement: .confirmationAction) {
            if saving {
                ProgressView().controlSize(.small)
            } else {
                Button(action: save) {
                    Text(schedule == nil ? localized("Create", table: "Schedules") : localized("Save", table: "Shared"))
                        .fontWeight(.semibold)
                }
                .maxPointerCursor()
                .disabled(!canSave)
                .accessibilityIdentifier("schedule-editor-save")
            }
        }
    }

    /// "Open chat" for the schedule's home chat, where its runs land
    /// (task 567). Only a stored schedule on an engine with home
    /// chats has one; a deleted home or an older engine offers none,
    /// as today.
    @ViewBuilder
    private var openChatButton: some View {
        if let conversationID = schedule?.conversationID,
            session.engineHasScheduleHomeChat, let onOpenChat
        {
            Button {
                onOpenChat(conversationID)
            } label: {
                HStack(spacing: 8) {
                    MaxIcon.chat.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 18, height: 18)
                        .accessibilityHidden(true)
                    Text(localized("Open chat", table: "Schedules"))
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .accessibilityIdentifier("schedule-open-chat")
        }
    }

    /// The schedule's active switch, when it should start on its own.
    private var activeCard: some View {
        ScheduleFormCard {
            ScheduleFormRow(label: localized("Active", table: "Schedules")) {
                Toggle(isOn: $draft.enabled) {
                    Text(localized("Active", table: "Schedules"))
                }
                .toggleStyle(.maxSwitch)
                .labelsHidden()
                .accessibilityIdentifier("schedule-editor-active")
            }
        }
    }

    /// "Run now" and "See run history" for a stored schedule, on an engine
    /// that lists `schedule_run_now` (task 541). Run now is off while the
    /// schedule is paused, blocked or under a hold, because the engine
    /// would refuse it with a 409; the history stays reachable for any
    /// stored schedule. Both apps get the same controls from this sheet.
    @ViewBuilder
    private var runActions: some View {
        if let schedule, session.engineHasScheduleRunNow {
            VStack(spacing: 12) {
                Button {
                    Task { await session.runNow(schedule) }
                } label: {
                    HStack(spacing: 8) {
                        if session.isRunningNow {
                            ProgressView().controlSize(.small)
                        } else {
                            MaxIcon.play.image
                                .renderingMode(.template)
                                .resizable()
                                .scaledToFit()
                                .frame(width: 18, height: 18)
                                .accessibilityHidden(true)
                        }
                        Text(localized("Run now", table: "Schedules"))
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .disabled(
                    session.isRunningNow || !schedule.enabled || schedule.blocked != nil
                        || session.holdPaused == true
                )
                .accessibilityIdentifier("schedule-run-now")
                Button {
                    historySchedule = schedule
                } label: {
                    HStack(spacing: 8) {
                        MaxIcon.clockThree.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 18, height: 18)
                            .accessibilityHidden(true)
                        Text(localized("See run history", table: "Schedules"))
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .accessibilityIdentifier("schedule-run-history")
            }
        }
    }

    private var promptCard: some View {
        TextField(text: $draft.prompt, prompt: Text(localized("What should Max do?", table: "Schedules")), axis: .vertical) {
            Text(localized("What should Max do?", table: "Schedules"))
        }
        .font(MaxTheme.TextStyle.body.font)
        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
        .lineLimit(3...8)
        .textFieldStyle(.plain)
        .accessibilityIdentifier("schedule-editor-prompt")
        .focused($promptFocused)
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.groupedSurface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    /// The captions under the cards: what still blocks saving, the
    /// risky-action promise for a new schedule, and a refused save.
    private var notes: some View {
        VStack(alignment: .leading, spacing: 4) {
            switch draft.problem(now: .now) {
            case .pastTime?:
                MaxTheme.text(localized("Pick a time in the future.", table: "Schedules"), style: .caption)
            case .noDays?:
                MaxTheme.text(localized("Pick at least one day.", table: "Schedules"), style: .caption)
            case .noPrompt?, nil:
                EmptyView()
            }
            if draft.isHighToken {
                ScheduleHighTokenLabel(accessibilityIdentifier: "schedule.editor.highToken")
                MaxTheme.text(
                    localized(
                        "It runs more often than once an hour, so it can use a lot of tokens.",
                        table: "Schedules"
                    ),
                    style: .caption
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            if schedule == nil {
                MaxTheme.text(localized("Scheduled work asks before risky actions.", table: "Schedules"), style: .caption)
            }
            if let notice = session.runNowNotice {
                MaxTheme.verbatim(notice, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("schedule-run-now-notice")
            }
            if let failure = session.runNowFailure {
                ScheduleSheetFailure(message: failure)
                    .accessibilityIdentifier("schedule-run-now-failure")
            }
            if let failure = session.sheetFailure {
                ScheduleSheetFailure(message: failure)
                    .padding(.top, 8)
            }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    // MARK: - Saving

    /// A new schedule needs a complete draft; an edit also needs a change.
    private var canSave: Bool {
        if let schedule {
            return draft.patch(for: schedule, now: .now, timeZone: timeZone) != nil
        }
        return draft.spec(now: .now, timeZone: timeZone) != nil
    }

    private func save() {
        let zone = timeZone
        if let schedule {
            guard let patch = draft.patch(for: schedule, now: .now, timeZone: zone) else { return }
            run { await session.update(schedule, patch: patch) }
        } else {
            guard let spec = draft.spec(now: .now, timeZone: zone) else { return }
            run { await session.create(spec) }
        }
    }

    private func run(_ send: @escaping @MainActor () async -> Bool) {
        saving = true
        Task {
            let saved = await send()
            saving = false
            if saved { dismiss() }
        }
    }
}
