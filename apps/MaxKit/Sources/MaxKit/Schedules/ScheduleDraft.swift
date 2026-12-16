import Foundation

/// What the schedule editor holds: the prompt and the timing in plain
/// choices. It builds the create body or the edit patch; the views only
/// bind to its fields.
public struct ScheduleDraft: Equatable, Sendable {
    public var prompt: String
    public var repeats: ScheduleRepeat
    public var hour: Int
    public var minute: Int
    /// Cron weekdays (0 is Sunday) a weekly schedule runs on.
    public var weekdays: Set<Int>
    public var dayOfMonth: Int
    /// When a one-off runs.
    public var runAt: Date
    /// The stored cron of a schedule made elsewhere that fits no choice.
    /// The editor shows it read-only while `repeats` is `custom` and
    /// replaces it whole when the owner picks another choice.
    public var customCron: String?
    /// Whether the schedule runs on its own. A new schedule starts active;
    /// editing one starts from its stored switch.
    public var enabled: Bool

    public init(
        prompt: String, repeats: ScheduleRepeat, hour: Int, minute: Int, weekdays: Set<Int>,
        dayOfMonth: Int, runAt: Date, customCron: String?, enabled: Bool = true
    ) {
        self.prompt = prompt
        self.repeats = repeats
        self.hour = hour
        self.minute = minute
        self.weekdays = weekdays
        self.dayOfMonth = dayOfMonth
        self.runAt = runAt
        self.customCron = customCron
        self.enabled = enabled
    }

    /// A new schedule: every day at 09:00, the weekly choice on today's
    /// weekday, the monthly one on today's day (at most the 28th, so it
    /// runs every month) and a one-off an hour from now.
    public static func new(now: Date, calendar: Calendar) -> ScheduleDraft {
        let day = calendar.component(.day, from: now)
        return ScheduleDraft(
            prompt: "", repeats: .daily, hour: 9, minute: 0,
            weekdays: [scheduleCronWeekday(now, calendar: calendar)],
            dayOfMonth: min(day, 28), runAt: defaultOnceRunAt(now: now, calendar: calendar),
            customCron: nil
        )
    }

    /// The draft for editing a stored schedule. A cron that fits no choice
    /// reads as `custom` and keeps the new-schedule defaults for the
    /// other choices.
    public static func editing(_ schedule: Schedule, now: Date, calendar: Calendar) -> ScheduleDraft {
        var draft = ScheduleDraft.new(now: now, calendar: calendar)
        draft.prompt = schedule.prompt
        draft.enabled = schedule.enabled
        switch schedule.kind {
        case .once:
            draft.repeats = .once
            if let runAt = schedule.runAt, let date = parseISO8601Date(runAt) {
                draft.runAt = date
            }
        case .cron:
            if let cron = schedule.cron, let recurrence = scheduleRecurrence(cron: cron) {
                draft.repeats = recurrence.repeats
                draft.hour = recurrence.hour
                draft.minute = recurrence.minute
                if recurrence.repeats == .weekly { draft.weekdays = recurrence.weekdays }
                if recurrence.repeats == .monthly { draft.dayOfMonth = recurrence.dayOfMonth }
            } else {
                draft.repeats = .custom
                draft.customCron = schedule.cron
            }
        case .unknown:
            // A kind from a newer engine: the editor cannot express it, so
            // it reads as custom and only the prompt can change.
            draft.repeats = .custom
            draft.customCron = schedule.cron
        }
        return draft
    }

    public var trimmedPrompt: String {
        prompt.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public var recurrence: ScheduleRecurrence {
        ScheduleRecurrence(
            repeats: repeats, hour: hour, minute: minute, weekdays: weekdays, dayOfMonth: dayOfMonth
        )
    }

    /// Why the draft cannot be saved yet, or nil when it can.
    public func problem(now: Date) -> ScheduleDraftProblem? {
        if trimmedPrompt.isEmpty { return .noPrompt }
        switch repeats {
        case .once: return runAt > now ? nil : .pastTime
        case .weekly: return weekdays.isEmpty ? .noDays : nil
        case .custom: return nil
        case .daily, .weekdays, .monthly: return scheduleCron(recurrence) == nil ? .noDays : nil
        }
    }

    /// The create body, or nil until the draft can be saved. New schedules
    /// ask before risky actions, link no goal, do not ask for the Mac's
    /// screen up front, name no provider (the engine pins its own) and run
    /// in this device's time zone.
    public func spec(now: Date, timeZone: TimeZone) -> ScheduleSpec? {
        guard problem(now: now) == nil, let kind = repeats.kind else { return nil }
        return ScheduleSpec(
            goalID: nil, prompt: trimmedPrompt, kind: kind,
            cron: kind == .cron ? scheduleCron(recurrence) : nil,
            runAt: kind == .once ? scheduleRunAtString(runAt, timeZone: timeZone) : nil,
            timezone: timeZone.identifier, needsDesktop: false, approvalMode: .askRisky,
            provider: nil, enabled: enabled
        )
    }

    /// The edit patch for `schedule`, or nil when the draft cannot be
    /// saved or changes nothing. It carries only what changed: a new
    /// prompt, and a new timing (kind, cron or one-off time, and the
    /// editor's time zone, which is the schedule's own for a stored one)
    /// only when the timing differs from the stored one, so an unchanged
    /// timing keeps its zone. A custom cron is never
    /// sent back. The goal, the Mac-screen check, the mode and the
    /// provider stay as stored; the active switch is sent only when it
    /// differs from the stored one.
    public func patch(for schedule: Schedule, now: Date, timeZone: TimeZone) -> SchedulePatch? {
        guard problem(now: now) == nil else { return nil }
        var patch = SchedulePatch(
            goalID: nil, prompt: nil, kind: nil, cron: nil, runAt: nil, timezone: nil,
            needsDesktop: nil, approvalMode: nil, provider: nil, enabled: nil
        )
        if trimmedPrompt != schedule.prompt {
            patch.prompt = trimmedPrompt
        }
        if let kind = repeats.kind, timingChanged(from: schedule) {
            patch.kind = kind
            patch.cron = kind == .cron ? scheduleCron(recurrence) : nil
            patch.runAt = kind == .once ? scheduleRunAtString(runAt, timeZone: timeZone) : nil
            patch.timezone = timeZone.identifier
        }
        if enabled != schedule.enabled {
            patch.enabled = enabled
        }
        return patch.prompt == nil && patch.kind == nil && patch.enabled == nil ? nil : patch
    }

    private func timingChanged(from schedule: Schedule) -> Bool {
        switch repeats {
        case .custom:
            return false
        case .once:
            guard schedule.kind == .once, let stored = schedule.runAt.flatMap(parseISO8601Date) else {
                return true
            }
            return Int(stored.timeIntervalSince1970) != Int(runAt.timeIntervalSince1970)
        case .daily, .weekdays, .weekly, .monthly:
            guard schedule.kind == .cron, let stored = schedule.cron else { return true }
            return scheduleRecurrence(cron: stored).flatMap(scheduleCron) != scheduleCron(recurrence)
        }
    }
}

/// Why a draft cannot be saved; the editor words it under the form.
public enum ScheduleDraftProblem: Equatable, Sendable {
    case noPrompt
    case pastTime
    case noDays
}
