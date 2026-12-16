import Foundation

/// Words for a schedule's cron, in the given locale: "Every minute",
/// "Every 15 minutes", "Every hour", "Every 2 hours", "Weekdays at 9:00 AM",
/// "Monthly on day 1 at 9:00 AM", times in the locale's own clock. A cron the recogniser does not know reads
/// "Custom schedule", never the raw cron; a missing cron reads "Repeats".
///
/// The Ideas rows use it too: a schedule idea shows its prompt and its cron
/// in words, so the helper is public.
public func cronSubtitle(_ cron: String?, locale: Locale) -> String {
    guard let cron else {
        return word("Repeats", locale: locale)
    }
    let fields = cron.split(separator: " ").map(String.init)
    guard fields.count == 5 else {
        return word("Custom schedule", locale: locale)
    }
    return minuteWords(fields, locale: locale)
        ?? hourlyWords(fields, locale: locale)
        ?? dailyWords(fields, locale: locale)
        ?? monthlyWords(fields, locale: locale)
        ?? word("Custom schedule", locale: locale)
}

/// `* * * * *` and `*/N * * * *`.
private func minuteWords(_ fields: [String], locale: Locale) -> String? {
    guard fields[1...4].allSatisfy({ $0 == "*" }), let step = stepField(fields[0], limit: 59) else {
        return nil
    }
    if step == 1 {
        return word("Every minute", locale: locale)
    }
    return String(localized: LocalizedStringResource("Every \(step) minutes", table: "Schedules", locale: locale, bundle: .module))
}

/// `M * * * *` and `M */N * * *`.
private func hourlyWords(_ fields: [String], locale: Locale) -> String? {
    guard fields[2...4].allSatisfy({ $0 == "*" }),
        let minute = clockField(fields[0], limit: 59),
        let step = stepField(fields[1], limit: 23)
    else {
        return nil
    }
    if step > 1 {
        return String(localized: LocalizedStringResource("Every \(step) hours", table: "Schedules", locale: locale, bundle: .module))
    }
    if minute == 0 {
        return word("Every hour", locale: locale)
    }
    return String(
        localized: LocalizedStringResource("Every hour at \(minute) min past", table: "Schedules", locale: locale, bundle: .module)
    )
}

/// `M H * * D` for every day, weekdays, weekends or one weekday.
private func dailyWords(_ fields: [String], locale: Locale) -> String? {
    guard let minute = clockField(fields[0], limit: 59),
        let hour = clockField(fields[1], limit: 23),
        fields[2] == "*", fields[3] == "*",
        let days = dayWords(fields[4], locale: locale)
    else {
        return nil
    }
    let time = localeClockText(hour: hour, minute: minute, locale: locale)
    return String(localized: LocalizedStringResource("\(days) at \(time)", table: "Schedules", locale: locale, bundle: .module))
}

/// `M H D * *`: one day of every month.
private func monthlyWords(_ fields: [String], locale: Locale) -> String? {
    guard let minute = clockField(fields[0], limit: 59),
        let hour = clockField(fields[1], limit: 23),
        let day = clockField(fields[2], limit: 31), day >= 1,
        fields[3] == "*", fields[4] == "*"
    else {
        return nil
    }
    let time = localeClockText(hour: hour, minute: minute, locale: locale)
    return String(
        localized: LocalizedStringResource("Monthly on day \(day) at \(time)", table: "Schedules", locale: locale, bundle: .module)
    )
}

/// `*` as a step of one, or `*/N` within `1...limit`; nil for anything else.
private func stepField(_ field: String, limit: Int) -> Int? {
    if field == "*" { return 1 }
    guard field.hasPrefix("*/"), let step = Int(field.dropFirst(2)), (1...limit).contains(step) else {
        return nil
    }
    return step
}

/// A plain number field inside its clock range, or nil for any pattern.
private func clockField(_ field: String, limit: Int) -> Int? {
    guard let value = Int(field), (0...limit).contains(value) else { return nil }
    return value
}

private func word(_ key: String.LocalizationValue, locale: Locale) -> String {
    String(localized: LocalizedStringResource(key, table: "Schedules", locale: locale, bundle: .module))
}

/// The weekday words for a day-of-week field, or nil when unrecognised.
private func dayWords(_ field: String, locale: Locale) -> String? {
    switch field {
    case "*":
        return word("Every day", locale: locale)
    case "1-5", "1,2,3,4,5":
        return word("Weekdays", locale: locale)
    case "0,6", "6,0", "0,7", "7,0", "6,7", "7,6":
        return word("Weekends", locale: locale)
    default:
        guard let day = Int(field) else { return nil }
        return weekdayWords(day, locale: locale)
    }
}

/// "Mondays" and so on for one cron weekday, where 0 and 7 are Sunday.
private func weekdayWords(_ day: Int, locale: Locale) -> String? {
    switch day {
    case 0, 7: return word("Sundays", locale: locale)
    case 1: return word("Mondays", locale: locale)
    case 2: return word("Tuesdays", locale: locale)
    case 3: return word("Wednesdays", locale: locale)
    case 4: return word("Thursdays", locale: locale)
    case 5: return word("Fridays", locale: locale)
    case 6: return word("Saturdays", locale: locale)
    default: return nil
    }
}
