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
                    MaxTheme.text(localized("Schedules"), style: .screenTitle)
                }
                if let failure = session.failure, !session.schedules.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, title == .shown ? 0 : MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .refreshable { await session.load() }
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
            Button(role: .destructive) {
                Task { _ = await session.delete(schedule) }
            } label: {
                Text("Delete", bundle: .module)
            }
            Button(role: .cancel) {} label: { Text("Cancel", bundle: .module) }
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
                .accessibilityLabel(Text(localized("Loading schedules")))
        } else if let failure = session.failure, session.schedules.isEmpty {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load schedules"), failure: failure,
                action: retry
            )
        } else {
            VStack(spacing: 0) {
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
            createRow
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again"), isRunning: session.isLoading) {
            Task { await session.load() }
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

/// One schedule row: the kind glyph, the prompt on one line, the subtitle,
/// the enabled toggle and the trailing ellipsis menu, which also holds
/// how risky actions run: Ask Risky, or Full Auto behind a device proof.
struct ScheduleRow: View {
    let schedule: Schedule
    let subtitle: String
    let onEnabled: (Bool) -> Void
    let onApprovalMode: (ApprovalMode) -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            glyph
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(schedule.prompt, style: .rowTitle)
                    .lineLimit(1)
                MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                if let blockedLine = scheduleBlockedLine(schedule.blocked, locale: .current) {
                    MaxTheme.verbatim(blockedLine, style: .caption)
                }
            }
            Spacer(minLength: 8)
            Toggle(
                isOn: Binding(
                    get: { schedule.enabled },
                    set: { onEnabled($0) }
                )
            ) {
                MaxTheme.text(localized("Enabled"), style: .body)
            }
            .labelsHidden()
            .accessibilityLabel(Text(localized("Enabled for \(schedule.prompt)")))
            Menu {
                Button {
                    onApprovalMode(.askRisky)
                } label: {
                    Text("Ask before risky actions", bundle: .module)
                }
                .disabled(schedule.approvalMode == .askRisky)
                Button {
                    onApprovalMode(.fullAuto)
                } label: {
                    Text("Full Auto", bundle: .module)
                }
                .disabled(schedule.approvalMode == .fullAuto)
                Button(role: .destructive, action: onDelete) { Text("Delete", bundle: .module) }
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
            .accessibilityLabel(Text(localized("Options for \(schedule.prompt)")))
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
            MaxTheme.text(localized("Create a schedule"), style: .sheetTitle)
                .frame(maxWidth: .infinity, alignment: .center)
            field(localized("Prompt")) {
                TextField(localized("What should Max do?"), text: $prompt)
            }
            Picker(localized("Kind"), selection: $kind) {
                Text(localized("Repeat")).tag(ScheduleKind.cron)
                Text(localized("Once")).tag(ScheduleKind.once)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            if kind == .cron {
                field(localized("Cron")) {
                    TextField("0 9 * * 1-5", text: $cron)
                    MaxTheme.text(
                        localized("minute hour day month weekday"), style: .caption
                    )
                }
            } else {
                DatePicker(localized("Run at"), selection: $runAt,
                    displayedComponents: [.date, .hourAndMinute]
                )
            }
            field(localized("Timezone")) {
                TextField(localized("Timezone"), text: $timezone)
            }
            field(localized("Goal")) {
                Picker(localized("Goal"), selection: $goalID) {
                    Text(localized("None")).tag(String?.none)
                    ForEach(session.goals) { goal in
                        Text(goal.title).tag(String?.some(goal.id))
                    }
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            Toggle(isOn: $needsDesktop) {
                MaxTheme.text(localized("Needs desktop"), style: .body)
            }
            MaxTheme.text(
                localized("Scheduled work asks before risky actions."), style: .caption
            )
            if let failure = session.sheetFailure {
                MaxTheme.verbatim(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
            buttons
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            Button { dismiss() } label: { Text("Cancel", bundle: .module) }
                .buttonStyle(.bordered)
                .frame(maxWidth: .infinity)
            Button {
                guard let spec else { return }
                Task {
                    if await session.create(spec) { dismiss() }
                }
            } label: {
                Text(localized("Create schedule"))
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

    /// The spec the sheet sends: new schedules ask before risky actions
    /// and name no provider, so the engine pins them to the provider it
    /// runs. Nil until the timezone names a real zone, which the one-off
    /// offset comes from.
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
            approvalMode: .askRisky,
            provider: nil,
            enabled: true
        )
    }

    @ViewBuilder
    private func field<Content: View>(
        _ title: LocalizedStringResource, @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(title, style: .caption)
            content()
        }
    }
}
