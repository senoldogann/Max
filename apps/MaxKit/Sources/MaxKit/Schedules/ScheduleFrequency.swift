import Foundation

/// Whether a cron can fire more often than once an hour: two of its
/// wall-clock slots on a matching day land less than 60 minutes
/// apart. Exactly an hour apart is not high-token. The pair that
/// straddles midnight needs no check of its own: it can only come
/// within the hour when the day's first and last hours are 0 and 23
/// with different minutes, and then those minutes already land
/// within the hour of each other in the first hour. A missing or
/// unparseable cron is not marked: the engine never stores one, and a
/// warning the owner cannot act on helps nobody. Slots are wall-clock,
/// like the engine's 15-minute floor, so a spring-forward morning can
/// still compress one pair.
public func scheduleCronIsHighToken(_ cron: String?) -> Bool {
    guard let cron else { return false }
    let fields = cron.split(whereSeparator: \.isWhitespace).map(String.init)
    guard fields.count == 5,
        fields.allSatisfy({ $0.allSatisfy { "0123456789*/,-".contains($0) } }),
        let minutes = cronFieldValues(fields[0], low: 0, high: 59),
        let hours = cronFieldValues(fields[1], low: 0, high: 23),
        cronFieldValues(fields[2], low: 1, high: 31) != nil,
        cronFieldValues(fields[3], low: 1, high: 12) != nil,
        cronFieldValues(fields[4], low: 0, high: 7) != nil
    else {
        return false
    }
    let slots = Set(hours.flatMap { hour in minutes.map { hour * 60 + $0 } }).sorted()
    return zip(slots, slots.dropFirst()).contains { earlier, later in later - earlier < 60 }
}

/// Whether a stored schedule is high-token. A one-off runs once, and a
/// kind this build does not know is not guessed at.
public func scheduleIsHighToken(_ schedule: Schedule) -> Bool {
    schedule.kind == .cron && scheduleCronIsHighToken(schedule.cron)
}

extension ScheduleDraft {
    /// Whether the timing the editor currently holds is high-token.
    /// The editor's own choices run at most once a day, so only a
    /// custom cron made elsewhere can be; picking another choice
    /// replaces it and the warning goes with it.
    public var isHighToken: Bool {
        repeats == .custom && scheduleCronIsHighToken(customCron)
    }
}

/// The values one cron field selects, `low` to `high`, or nil when the
/// field is not a list of numbers, ranges and steps inside that range.
/// A lone number with a step (`5/20`) runs to the top of the range,
/// as cron reads it.
private func cronFieldValues(_ field: String, low: Int, high: Int) -> Set<Int>? {
    var values: Set<Int> = []
    for item in field.split(separator: ",", omittingEmptySubsequences: false) {
        let parts = item.split(separator: "/", omittingEmptySubsequences: false)
        guard parts.count == 1 || parts.count == 2 else { return nil }
        // A step wider than the field selects only its first value, so
        // clamp it to the field's width: a step past Int's range (or
        // Int.max itself) must neither read as unparseable nor reach
        // stride, whose next value would overflow.
        let step: Int
        if parts.count == 2 {
            guard !parts[1].isEmpty,
                parts[1].allSatisfy({ "0123456789".contains($0) })
            else { return nil }
            step = min(Int(parts[1]) ?? .max, high - low + 1)
        } else {
            step = 1
        }
        guard step >= 1 else { return nil }
        let bounds: (Int, Int)
        if parts[0] == "*" {
            bounds = (low, high)
        } else if parts[0].contains("-") {
            let ends = parts[0].split(separator: "-", omittingEmptySubsequences: false)
            guard ends.count == 2, let start = Int(ends[0]), let end = Int(ends[1]) else {
                return nil
            }
            bounds = (start, end)
        } else {
            guard let start = Int(parts[0]) else { return nil }
            bounds = (start, parts.count == 2 ? high : start)
        }
        guard low <= bounds.0, bounds.0 <= bounds.1, bounds.1 <= high else { return nil }
        values.formUnion(stride(from: bounds.0, through: bounds.1, by: step))
    }
    return values.isEmpty ? nil : values
}
