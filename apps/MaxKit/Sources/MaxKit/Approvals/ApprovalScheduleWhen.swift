import Foundation

/// A schedule card's When row in plain words (task 802). The engine sends
/// either a five-field cron or a one-off local time, then the schedule's
/// zone, separated by a middle dot. A cron the editor's choices cover
/// reads as words ("Every day at 9:00 AM", "Hafta içi saat 09:00"); any
/// other cron falls back to its own text. A one-off reads as a localized
/// date and time. The zone shows only when it differs from the device's.
public func approvalScheduleWhenText(
    _ raw: String,
    deviceTimeZone: TimeZone = .current,
    calendar: Calendar = .current,
    locale: Locale = .current
) -> String {
    let (value, zoneID) = splitScheduleWhen(raw)
    let zone = zoneID.flatMap { TimeZone(identifier: $0) }
    var zoned = calendar
    if let zone { zoned.timeZone = zone }
    let words = scheduleWhenValueText(value, calendar: zoned, locale: locale)
    guard let zone, zone.identifier != deviceTimeZone.identifier else { return words }
    return "\(words) · \(zoneID ?? zone.identifier)"
}

/// Splits "value · zone" into its trimmed parts; a raw value without a
/// zone keeps its whole text and an empty zone.
private func splitScheduleWhen(_ raw: String) -> (value: String, zoneID: String?) {
    guard let separator = raw.range(of: " · ", options: .backwards) else {
        return (raw.trimmingCharacters(in: .whitespaces), nil)
    }
    let value = String(raw[..<separator.lowerBound]).trimmingCharacters(in: .whitespaces)
    let zone = String(raw[separator.upperBound...]).trimmingCharacters(in: .whitespaces)
    return (value, zone.isEmpty ? nil : zone)
}

/// One stored schedule time: a recurrence in words, a localized one-off,
/// or the original text when it fits neither.
private func scheduleWhenValueText(_ value: String, calendar: Calendar, locale: Locale) -> String {
    if let recurrence = scheduleRecurrence(cron: value) {
        return scheduleRecurrenceText(recurrence, calendar: calendar, locale: locale)
    }
    if let date = scheduleOnceDate(value, calendar: calendar) {
        let day = date.formatted(dayMonthYearStyle(calendar: calendar, locale: locale))
        let time = date.formatted(localeTimeStyle(calendar: calendar, locale: locale))
        return String(
            localized: LocalizedStringResource(
                "\(day) at \(time)", table: "Schedules", locale: locale, bundle: .module
            )
        )
    }
    return value
}

/// Parses the engine's local "YYYY-MM-DD HH:mm" in the schedule's zone.
private func scheduleOnceDate(_ value: String, calendar: Calendar) -> Date? {
    let parts = value.split(separator: " ", omittingEmptySubsequences: true)
    guard parts.count == 2 else { return nil }
    let dateParts = parts[0].split(separator: "-", omittingEmptySubsequences: false)
    let timeParts = parts[1].split(separator: ":", omittingEmptySubsequences: false)
    guard dateParts.count == 3, timeParts.count == 2,
        let year = Int(String(dateParts[0])), let month = Int(String(dateParts[1])),
        let day = Int(String(dateParts[2])), let hour = Int(String(timeParts[0])),
        let minute = Int(String(timeParts[1])),
        (1...12).contains(month), (1...31).contains(day), (0...23).contains(hour),
        (0...59).contains(minute)
    else {
        return nil
    }
    return calendar.date(from: DateComponents(year: year, month: month, day: day, hour: hour, minute: minute))
}
