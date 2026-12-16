import Foundation
import MaxKit
import SwiftUI

/// The inspector's Activity segment (`docs/mac-design.md` step 4): the
/// schedules summary first — "N scheduled tasks", collapsible, each row
/// an icon, a bold title, a relative time and a gray detail line — then
/// "See all scheduled tasks" to the Schedules page, then the Today /
/// Yesterday activity timeline. The glance; the rail's Activity and
/// Schedules pages stay the full lists.
///
/// It reads the root's own `ActivitySession` and `SchedulesSession`, the
/// ones the pages use, so opening the segment loads what the pages
/// would and never fetches twice. Rows open what they describe: a
/// schedule row opens the Schedules page, an activity row its chat or
/// its approval, as the Activity page's rows do.
struct MacInspectorActivity: View {
    let activitySession: ActivitySession?
    let schedulesSession: SchedulesSession?
    let onOpenApproval: (String) -> Void
    let onOpenConversation: (String) -> Void
    let onOpenSchedules: () -> Void

    @State private var schedulesExpanded = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                schedulesSummary
                if let activitySession {
                    ActivityScreen(
                        embeddedSession: activitySession,
                        scrolls: false,
                        onOpenApproval: onOpenApproval,
                        onOpenConversation: onOpenConversation
                    )
                } else {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, MaxTheme.Spacing.sectionGap)
                }
            }
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("inspector-activity")
        // Keyed on the sessions, so the fresh ones a reconnect builds
        // load their own rows. The schedules keep the page's freshness
        // rule; activity reloads on every open, as its page does.
        .task(id: sessionIDs) { await load() }
    }

    private var sessionIDs: [ObjectIdentifier] {
        [activitySession.map(ObjectIdentifier.init), schedulesSession.map(ObjectIdentifier.init)]
            .compactMap { $0 }
    }

    private func load() async {
        await schedulesSession?.loadIfStale(now: .now)
        await activitySession?.load()
    }

    // MARK: - The schedules summary

    @ViewBuilder
    private var schedulesSummary: some View {
        VStack(alignment: .leading, spacing: 0) {
            summaryHeader
            if schedulesExpanded {
                summaryRows
            }
            seeAllButton
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    private var summaryHeader: some View {
        Button {
            if reduceMotion {
                schedulesExpanded.toggle()
            } else {
                withAnimation(.easeOut(duration: 0.15)) { schedulesExpanded.toggle() }
            }
        } label: {
            HStack(spacing: 8) {
                MaxTheme.verbatim(summaryTitle, style: .rowTitle)
                Spacer(minLength: 0)
                MaxIcon.collapse.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .rotationEffect(.degrees(schedulesExpanded ? 0 : -90))
                    .accessibilityHidden(true)
            }
            .frame(minHeight: 36)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityLabel(summaryTitle)
        .accessibilityValue(
            schedulesExpanded
                ? String(localized: "Expanded") : String(localized: "Collapsed")
        )
        .accessibilityIdentifier("inspector-schedules-summary")
    }

    private var summaryTitle: String {
        String(localized: "\(schedulesSession?.schedules.count ?? 0) scheduled tasks")
    }

    @ViewBuilder
    private var summaryRows: some View {
        if let schedulesSession {
            if let failure = schedulesSession.failure, schedulesSession.schedules.isEmpty {
                MaxInlineError(message: failure, action: retrySchedules)
                    .padding(.vertical, 8)
            } else if schedulesSession.schedules.isEmpty && !schedulesSession.isLoading {
                MaxCompactStateView(icon: .clockThree, title: "No scheduled tasks yet.")
                    .accessibilityIdentifier("inspector-schedules-empty")
            } else {
                ForEach(sortedSchedules(schedulesSession.schedules)) { schedule in
                    scheduleRow(schedule)
                }
            }
        } else {
            ProgressView()
                .frame(maxWidth: .infinity)
                .padding(.vertical, 12)
        }
    }

    private var retrySchedules: MaxStateAction {
        MaxStateAction(
            title: "Try again", isRunning: schedulesSession?.isLoading ?? false
        ) {
            Task { await schedulesSession?.load() }
        }
    }

    /// Soonest next run first; a schedule that will not run (paused, a
    /// one-off past) keeps its place after the ones that will.
    private func sortedSchedules(_ schedules: [Schedule]) -> [Schedule] {
        let now = Date.now
        return schedules.sorted { first, second in
            let firstRun = scheduleNextRun(first, now: now, calendar: .current)
            let secondRun = scheduleNextRun(second, now: now, calendar: .current)
            switch (firstRun, secondRun) {
            case (let firstRun?, let secondRun?): return firstRun < secondRun
            case (_?, nil): return true
            case (nil, _?): return false
            case (nil, nil): return first.createdAt < second.createdAt
            }
        }
    }

    private func scheduleRow(_ schedule: Schedule) -> some View {
        Button(action: onOpenSchedules) {
            HStack(alignment: .top, spacing: 12) {
                scheduleGlyph(schedule).image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: 24)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        MaxTheme.verbatim(
                            activityPromptTitle(schedule.prompt), style: .rowTitle
                        )
                        .lineLimit(1)
                        Spacer(minLength: 0)
                        if let next = scheduleNextRun(
                            schedule, now: .now, calendar: .current
                        ) {
                            MaxTheme.verbatim(
                                relativeText(next), style: .caption
                            )
                        }
                    }
                    MaxTheme.verbatim(detailLine(schedule), style: .rowSubtitle)
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.vertical, 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityHint(Text("Opens the Schedules page"))
        .accessibilityIdentifier("inspector-schedule-row")
    }

    /// "in 1 min": the next run relative to now, in the locale.
    private func relativeText(_ date: Date) -> String {
        let formatter = RelativeDateTimeFormatter()
        formatter.locale = .current
        formatter.unitsStyle = .short
        return formatter.localizedString(for: date, relativeTo: .now)
    }

    /// When it runs in words, and why it cannot when it cannot: the
    /// same words the Schedules page's row carries.
    private func detailLine(_ schedule: Schedule) -> String {
        var parts = [scheduleWhenText(schedule, calendar: .current, locale: .current)]
        if !schedule.enabled,
            let status = scheduleStatusText(
                schedule, now: .now, calendar: .current, locale: .current
            )
        {
            parts.append(status)
        }
        if let blocked = scheduleBlockedLine(schedule.blocked, locale: .current) {
            parts.append(blocked)
        }
        return parts.joined(separator: " · ")
    }

    private var seeAllButton: some View {
        Button(action: onOpenSchedules) {
            MaxTheme.text("See all scheduled tasks", style: .body, color: .link)
                .frame(minHeight: 36)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityIdentifier("inspector-see-all-schedules")
    }
}
