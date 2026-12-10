import SwiftUI

/// The Schedules screen: the schedules from maxd, their enabled toggles,
/// delete in the row menu, and "Create a schedule". See `docs/design.md`,
/// "Screens and components → Profile sheet" for the glyphs.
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
    /// already names the segment.
    public init(embeddedSession session: SchedulesSession) {
        self.session = session
        self.title = .embedded
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                if title == .shown {
                    MaxTheme.text("Schedules", style: .screenTitle)
                }
                content
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .task { await session.load() }
        .sheet(isPresented: $showCreate, onDismiss: session.clearSheetFailure) {
            CreateScheduleSheet(session: session)
        }
        .confirmationDialog(
            "Delete this schedule?",
            isPresented: deleteConfirmationPresented,
            titleVisibility: .visible,
            presenting: deletingSchedule
        ) { schedule in
            Button("Delete", role: .destructive) {
                Task { _ = await session.delete(schedule) }
            }
            Button("Cancel", role: .cancel) {}
        } message: { schedule in
            Text("\(schedule.prompt) will be deleted.")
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
        if session.isLoading && session.schedules.isEmpty {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .accessibilityLabel("Loading schedules")
        } else if let failure = session.failure, session.schedules.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                MaxTheme.text(failure, style: .body, color: .destructive)
                    .textSelection(.enabled)
                Button("Try again") {
                    Task { await session.load() }
                }
            }
        } else {
            VStack(spacing: 0) {
                ForEach(session.schedules) { schedule in
                    ScheduleRow(
                        schedule: schedule,
                        subtitle: scheduleSubtitle(
                            schedule, goals: session.goals, calendar: Calendar.current
                        ),
                        onEnabled: { enabled in
                            Task { await session.setEnabled(schedule, enabled: enabled) }
                        },
                        onDelete: { deletingSchedule = schedule }
                    )
                }
            }
            createRow
            if let failure = session.failure {
                MaxTheme.text(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
        }
    }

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
                MaxTheme.text("Create a schedule", style: .body)
                Spacer(minLength: 8)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Create a schedule")
    }
}

/// One schedule row: the kind glyph, the prompt on one line, the subtitle,
/// the enabled toggle and the trailing ellipsis menu.
struct ScheduleRow: View {
    let schedule: Schedule
    let subtitle: String
    let onEnabled: (Bool) -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            glyph
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(schedule.prompt, style: .rowTitle)
                    .lineLimit(1)
                MaxTheme.text(subtitle, style: .rowSubtitle)
            }
            Spacer(minLength: 8)
            Toggle(
                "Enabled",
                isOn: Binding(
                    get: { schedule.enabled },
                    set: { onEnabled($0) }
                )
            )
            .labelsHidden()
            .accessibilityLabel("Enabled for \(schedule.prompt)")
            Menu {
                Button("Delete", role: .destructive, action: onDelete)
            } label: {
                MaxIcon.more.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .contentShape(Rectangle())
            }
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .accessibilityLabel("Options for \(schedule.prompt)")
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }

    /// The kind glyph; a one-off calendar carries the yellow clock badge.
    private var glyph: some View {
        scheduleGlyph(schedule).image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(
                width: MaxTheme.Spacing.rowIconSize,
                height: MaxTheme.Spacing.rowIconSize
            )
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .overlay(alignment: .bottomTrailing) {
                if schedule.kind == .once {
                    ZStack {
                        Circle()
                            .fill(MaxTheme.ColorToken.badgeYellow.color)
                        MaxIcon.clockThree.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 8, height: 8)
                            .foregroundStyle(
                                MaxTheme.ColorToken.textPrimary.color
                            )
                    }
                    .frame(width: 12, height: 12)
                    .offset(x: 4, y: 4)
                }
            }
            .accessibilityHidden(true)
    }
}

/// The sheet for creating a schedule: prompt, repeat or once, the cron or
/// the date, timezone, an optional goal and the needs-desktop toggle.
private struct CreateScheduleSheet: View {
    let session: SchedulesSession

    @Environment(\.dismiss) private var dismiss
    @State private var prompt = ""
    @State private var kind: ScheduleKind = .cron
    @State private var cron = ""
    @State private var runAt = defaultOnceRunAt(now: Date(), calendar: Calendar.current)
    @State private var timezone = TimeZone.current.identifier
    @State private var goalID: String?
    @State private var needsDesktop = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            MaxTheme.text("Create a schedule", style: .sheetTitle)
                .frame(maxWidth: .infinity, alignment: .center)
            field("Prompt") {
                TextField("What should Max do?", text: $prompt)
            }
            Picker("Kind", selection: $kind) {
                Text("Repeat").tag(ScheduleKind.cron)
                Text("Once").tag(ScheduleKind.once)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            if kind == .cron {
                field("Cron") {
                    TextField("0 9 * * 1-5", text: $cron)
                    MaxTheme.text(
                        "minute hour day month weekday", style: .caption
                    )
                }
            } else {
                DatePicker(
                    "Run at", selection: $runAt,
                    displayedComponents: [.date, .hourAndMinute]
                )
            }
            field("Timezone") {
                TextField("Timezone", text: $timezone)
            }
            field("Goal") {
                Picker("Goal", selection: $goalID) {
                    Text("None").tag(String?.none)
                    ForEach(session.goals) { goal in
                        Text(goal.title).tag(String?.some(goal.id))
                    }
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            Toggle("Needs desktop", isOn: $needsDesktop)
            MaxTheme.text(
                "Scheduled work runs without asking for now.", style: .caption
            )
            if let failure = session.sheetFailure {
                MaxTheme.text(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
            buttons
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            Button("Cancel") { dismiss() }
                .buttonStyle(.bordered)
                .frame(maxWidth: .infinity)
            Button("Create schedule") {
                guard let spec else { return }
                Task {
                    if await session.create(spec) { dismiss() }
                }
            }
            .buttonStyle(.borderedProminent)
            .frame(maxWidth: .infinity)
            .disabled(!canCreate || spec == nil)
        }
    }

    private var canCreate: Bool {
        let hasPrompt = !prompt.trimmingCharacters(
            in: .whitespacesAndNewlines
        ).isEmpty
        let hasCron = kind == .once
            || !cron.trimmingCharacters(in: .whitespaces).isEmpty
        return hasPrompt && hasCron
    }

    /// The spec the sheet sends: every field stated, approval fixed to
    /// full_auto until scheduled ask_risky exists in the engine. Nil until
    /// the timezone names a real zone, which the one-off offset comes from.
    private var spec: ScheduleSpec? {
        let zoneName = timezone.trimmingCharacters(in: .whitespaces)
        guard let zone = TimeZone(identifier: zoneName) else { return nil }
        return ScheduleSpec(
            goalID: goalID,
            prompt: prompt.trimmingCharacters(in: .whitespacesAndNewlines),
            kind: kind,
            cron: kind == .cron
                ? cron.trimmingCharacters(in: .whitespaces) : nil,
            runAt: kind == .once
                ? scheduleRunAtString(runAt, timeZone: zone) : nil,
            timezone: zoneName,
            needsDesktop: needsDesktop,
            approvalMode: .fullAuto,
            provider: .claudeSubscription,
            enabled: true
        )
    }

    @ViewBuilder
    private func field<Content: View>(
        _ title: String, @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(title, style: .caption)
            content()
        }
    }
}
