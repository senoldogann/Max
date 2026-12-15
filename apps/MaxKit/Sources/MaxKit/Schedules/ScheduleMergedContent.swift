import Foundation

/// The content one patch would store, merged over the schedule, and
/// whether it changes what runs or when: the fields maxd binds a
/// Full Auto edit proof to (task 278). Prompt and cron compare as
/// maxd stores them (trimmed, whitespace-collapsed) and `runAt` as
/// an instant, so re-saving the same content asks for no proof.
struct MergedScheduleContent {
    var prompt: String
    var kind: ScheduleKind
    var cron: String?
    var runAt: String?
    var timezone: String
    var approvalMode: ApprovalMode
    var contentChanged: Bool
}

func mergedScheduleContent(_ schedule: Schedule, _ patch: SchedulePatch)
    -> MergedScheduleContent
{
    let prompt = patch.prompt ?? schedule.prompt
    let kind = patch.kind ?? schedule.kind
    // A kind switch clears the other kind's field, as the patch sends it.
    let cron = kind == .once ? nil : patch.cron ?? schedule.cron
    let runAt = kind == .cron ? nil : patch.runAt ?? schedule.runAt
    let timezone = patch.timezone ?? schedule.timezone
    let sameRunAt: Bool
    if let runAt, let stored = schedule.runAt,
        let new = parseISO8601Date(runAt), let old = parseISO8601Date(stored)
    {
        sameRunAt = new == old
    } else {
        sameRunAt = runAt == schedule.runAt
    }
    let contentChanged =
        prompt.trimmingCharacters(in: scheduleSpecWhitespace) != schedule.prompt
        || kind != schedule.kind
        || collapsedCron(cron) != collapsedCron(schedule.cron)
        || !sameRunAt
        || timezone != schedule.timezone
    return MergedScheduleContent(
        prompt: prompt, kind: kind, cron: cron, runAt: runAt, timezone: timezone,
        approvalMode: patch.approvalMode ?? schedule.approvalMode,
        contentChanged: contentChanged
    )
}

private func collapsedCron(_ cron: String?) -> String? {
    cron.map { value in
        value.unicodeScalars
            .split(whereSeparator: { scheduleCronWhitespace.contains($0) })
            .map { String($0) }
            .joined(separator: " ")
    }
}
