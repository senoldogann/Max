import Foundation
import XCTest
@testable import MaxKit

/// The plain repeat choices and their cron, both ways; the words a row
/// reads; the next run; and the weekday chips.
final class ScheduleRecurrenceTests: XCTestCase {
    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")

    private var mondayFirst: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.firstWeekday = 2
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    // MARK: - Choices to cron

    func testChoicesBuildTheirCron() {
        XCTAssertEqual(scheduleCron(ScheduleRecurrence(repeats: .daily, hour: 9, minute: 30)), "30 9 * * *")
        XCTAssertEqual(scheduleCron(ScheduleRecurrence(repeats: .weekdays, hour: 18, minute: 5)), "5 18 * * 1-5")
        XCTAssertEqual(
            scheduleCron(ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 0, weekdays: [5, 1, 3])),
            "0 7 * * 1,3,5"
        )
        XCTAssertEqual(scheduleCron(ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 0, weekdays: [0])), "0 7 * * 0")
        XCTAssertEqual(
            scheduleCron(ScheduleRecurrence(repeats: .monthly, hour: 8, minute: 0, dayOfMonth: 15)), "0 8 15 * *"
        )
    }

    func testWeeklyNormalisesToTheSimplerChoice() {
        let all = ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 0, weekdays: [0, 1, 2, 3, 4, 5, 6])
        XCTAssertEqual(scheduleCron(all), "0 7 * * *")
        let workWeek = ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 0, weekdays: [1, 2, 3, 4, 5])
        XCTAssertEqual(scheduleCron(workWeek), "0 7 * * 1-5")
    }

    func testChoicesThatCannotBeSentBuildNoCron() {
        XCTAssertNil(scheduleCron(ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 0, weekdays: [])))
        XCTAssertNil(scheduleCron(ScheduleRecurrence(repeats: .once, hour: 7, minute: 0)))
        XCTAssertNil(scheduleCron(ScheduleRecurrence(repeats: .custom, hour: 7, minute: 0)))
        XCTAssertNil(scheduleCron(ScheduleRecurrence(repeats: .daily, hour: 24, minute: 0)))
        XCTAssertNil(scheduleCron(ScheduleRecurrence(repeats: .monthly, hour: 9, minute: 0, dayOfMonth: 0)))
    }

    // MARK: - Cron to choices

    func testCronReadsBackAsChoices() {
        XCTAssertEqual(scheduleRecurrence(cron: "0 9 * * *"), ScheduleRecurrence(repeats: .daily, hour: 9, minute: 0))
        XCTAssertEqual(
            scheduleRecurrence(cron: "30 17 * * 1,2,3,4,5"), ScheduleRecurrence(repeats: .weekdays, hour: 17, minute: 30)
        )
        XCTAssertEqual(
            scheduleRecurrence(cron: "0 10 * * 6,0"),
            ScheduleRecurrence(repeats: .weekly, hour: 10, minute: 0, weekdays: [0, 6])
        )
        XCTAssertEqual(
            scheduleRecurrence(cron: "0 10 * * 7"), ScheduleRecurrence(repeats: .weekly, hour: 10, minute: 0, weekdays: [0])
        )
        XCTAssertEqual(
            scheduleRecurrence(cron: "0 10 * * 0,1,2,3,4,5,6"), ScheduleRecurrence(repeats: .daily, hour: 10, minute: 0)
        )
        XCTAssertEqual(
            scheduleRecurrence(cron: "0  9 1 * *"), ScheduleRecurrence(repeats: .monthly, hour: 9, minute: 0, dayOfMonth: 1)
        )
    }

    func testCronOutsideTheChoicesIsCustom() {
        let custom = [
            "*/15 * * * *", "0 * * * *", "0 */2 * * *", "0 9 1 6 *", "0 9 1 * 1", "0 9 * * 1-3",
            "0 9-17 * * *", "nonsense", "0 0 32 * *", "0 9 * * 8", "0 9 * * 1,", "+5 9 * * *",
        ]
        for cron in custom {
            XCTAssertNil(scheduleRecurrence(cron: cron), cron)
        }
    }

    func testEveryChoiceRoundTrips() {
        let recurrences = [
            ScheduleRecurrence(repeats: .daily, hour: 0, minute: 0),
            ScheduleRecurrence(repeats: .daily, hour: 23, minute: 59),
            ScheduleRecurrence(repeats: .weekdays, hour: 9, minute: 0),
            ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 30, weekdays: [1]),
            ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 30, weekdays: [0, 6]),
            ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 30, weekdays: [1, 3, 5]),
            ScheduleRecurrence(repeats: .monthly, hour: 8, minute: 15, dayOfMonth: 28),
            ScheduleRecurrence(repeats: .monthly, hour: 8, minute: 15, dayOfMonth: 31),
        ]
        for recurrence in recurrences {
            let cron = scheduleCron(recurrence)
            XCTAssertNotNil(cron)
            XCTAssertEqual(scheduleRecurrence(cron: cron ?? ""), recurrence, cron ?? "")
        }
        for cron in ["0 9 * * *", "5 18 * * 1-5", "0 7 * * 1,3,5", "0 7 * * 0", "0 8 15 * *"] {
            XCTAssertEqual(scheduleRecurrence(cron: cron).flatMap(scheduleCron), cron)
        }
    }

    // MARK: - Words

    func testRecurrenceReadsAsPlainWords() {
        func text(_ recurrence: ScheduleRecurrence, _ locale: Locale) -> String {
            scheduleRecurrenceText(recurrence, calendar: mondayFirst, locale: locale)
        }
        XCTAssertEqual(text(ScheduleRecurrence(repeats: .daily, hour: 8, minute: 15), english), "Every day at 8:15\u{202F}AM")
        XCTAssertEqual(text(ScheduleRecurrence(repeats: .weekdays, hour: 9, minute: 0), english), "Weekdays at 9:00\u{202F}AM")
        XCTAssertEqual(text(ScheduleRecurrence(repeats: .weekdays, hour: 9, minute: 0), turkish), "Hafta içi saat 09:00")
        XCTAssertEqual(
            text(ScheduleRecurrence(repeats: .weekly, hour: 10, minute: 0, weekdays: [1]), english), "Mondays at 10:00\u{202F}AM"
        )
        XCTAssertEqual(
            text(ScheduleRecurrence(repeats: .weekly, hour: 10, minute: 0, weekdays: [0, 6]), english), "Weekends at 10:00\u{202F}AM"
        )
        XCTAssertEqual(
            text(ScheduleRecurrence(repeats: .weekly, hour: 7, minute: 30, weekdays: [5, 1, 3]), english),
            "Mon, Wed, and Fri at 7:30\u{202F}AM"
        )
        XCTAssertEqual(
            text(ScheduleRecurrence(repeats: .monthly, hour: 9, minute: 0, dayOfMonth: 1), english),
            "Monthly on day 1 at 9:00\u{202F}AM"
        )
    }

    /// The row's time reads like the time picker: the locale's own clock,
    /// not a fixed 24-hour pattern.
    func testRowTimeFollowsTheLocaleClockLikeThePicker() throws {
        let recurrence = ScheduleRecurrence(repeats: .weekdays, hour: 21, minute: 5)
        let picker = Date.FormatStyle(date: .omitted, time: .shortened, locale: english, timeZone: mondayFirst.timeZone)
        let fivePastNine = try date("2026-12-09T21:05:00Z")
        let words = scheduleRecurrenceText(recurrence, calendar: mondayFirst, locale: english)
        XCTAssertEqual(words, "Weekdays at \(fivePastNine.formatted(picker))")
        XCTAssertEqual(words, "Weekdays at 9:05\u{202F}PM")
        XCTAssertEqual(scheduleRecurrenceText(recurrence, calendar: mondayFirst, locale: turkish), "Hafta içi saat 21:05")
        let ownerTimeZone = makeSchedule(kind: .cron, cron: "5 21 * * 1-5", runAt: nil)
        var istanbul = mondayFirst
        istanbul.timeZone = TimeZone(identifier: "Europe/Istanbul")!
        XCTAssertEqual(scheduleWhenText(ownerTimeZone, calendar: istanbul, locale: turkish), "Hafta içi saat 21:05")
    }

    func testRowWordsFallBackForACustomCron() {
        func when(_ cron: String) -> String {
            let schedule = makeSchedule(kind: .cron, cron: cron, runAt: nil)
            return scheduleWhenText(schedule, calendar: mondayFirst, locale: english)
        }
        XCTAssertEqual(when("0 9 * * 1,3"), "Mon and Wed at 9:00\u{202F}AM")
        XCTAssertEqual(when("0 */2 * * *"), "Every 2 hours")
        XCTAssertEqual(when("0 9 * * 1-3"), "Custom schedule")
    }

    func testRepeatLabels() {
        XCTAssertEqual(
            ScheduleRepeat.choices.map { scheduleRepeatLabel($0, locale: turkish) },
            ["Her gün", "Hafta içi", "Haftada bir", "Ayda bir", "Bir kez"]
        )
        XCTAssertEqual(scheduleRepeatLabel(.custom, locale: english), "Custom")
    }

    func testWeekdaysFollowTheCalendarWeekInTheLocale() throws {
        let turkishDays = scheduleWeekdays(calendar: mondayFirst, locale: turkish)
        XCTAssertEqual(turkishDays.map(\.cronValue), [1, 2, 3, 4, 5, 6, 0])
        XCTAssertEqual(turkishDays.first?.shortName, "Pzt")
        var sunday = Calendar(identifier: .gregorian)
        sunday.firstWeekday = 1
        let englishDays = scheduleWeekdays(calendar: sunday, locale: english)
        XCTAssertEqual(englishDays.map(\.cronValue), [0, 1, 2, 3, 4, 5, 6])
        XCTAssertEqual(englishDays.first?.shortName, "Sun")
        let wednesday = try XCTUnwrap(parseISO8601Date("2026-12-09T12:00:00+00:00"))
        XCTAssertEqual(scheduleCronWeekday(wednesday, calendar: mondayFirst), 3)
    }

    /// Every weekday chip shows on the grouped card in both appearances
    /// (task 873, slice 3): the state-glass wash blended over the card is
    /// never the card's own color, chosen or not, and the `textPrimary`
    /// words clear 4.5:1 on that blended wash.
    func testWeekdayChipsShowOnTheCardInLightAndDark() {
        let card = MaxTheme.ColorToken.groupedSurface.pair
        let words = MaxTheme.ColorToken.textPrimary.pair
        for chosen in [false, true] {
            let style = MaxStateGlass.style(active: chosen)
            for (wash, ground, text) in [
                (style.wash.pair.light, card.light, words.light),
                (style.wash.pair.dark, card.dark, words.dark),
            ] {
                let blended = Self.blended(wash, over: ground, opacity: style.washOpacity)
                XCTAssertNotEqual(blended, ground, "chosen: \(chosen)")
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text, blended), 4.5, "chosen: \(chosen)")
            }
        }
    }

    /// One hex color at `opacity` over another, as the wash renders.
    private static func blended(_ hex: String, over ground: String, opacity: Double) -> String {
        let top = MaxHex.components(hex)
        let bottom = MaxHex.components(ground)
        func mix(_ a: Double, _ b: Double) -> Double { a * opacity + b * (1 - opacity) }
        return MaxHex.string(
            red: mix(top.red, bottom.red),
            green: mix(top.green, bottom.green),
            blue: mix(top.blue, bottom.blue))
    }

    // MARK: - Next run and status

    func testNextRunFollowsTheChoice() throws {
        let wednesdayNoon = try date("2026-12-09T12:00:00Z")
        func next(_ cron: String, after now: Date) -> Date? {
            scheduleNextRun(makeSchedule(kind: .cron, cron: cron, runAt: nil), now: now, calendar: mondayFirst)
        }
        XCTAssertEqual(next("0 9 * * *", after: wednesdayNoon), try date("2026-12-10T09:00:00Z"))
        XCTAssertEqual(next("0 9 * * 1-5", after: try date("2026-12-11T12:00:00Z")), try date("2026-12-14T09:00:00Z"))
        XCTAssertEqual(next("30 7 * * 1,5", after: wednesdayNoon), try date("2026-12-11T07:30:00Z"))
        XCTAssertEqual(next("0 9 31 * *", after: wednesdayNoon), try date("2026-12-31T09:00:00Z"))
        // February has no 31st, so the next one is in March.
        XCTAssertEqual(next("0 9 31 * *", after: try date("2027-01-31T12:00:00Z")), try date("2027-03-31T09:00:00Z"))
        XCTAssertNil(next("*/30 * * * *", after: wednesdayNoon))
    }

    func testNoNextRunWhenPausedOrAlreadyRun() throws {
        let now = try date("2026-12-09T12:00:00Z")
        var paused = makeSchedule(kind: .cron, cron: "0 9 * * *", runAt: nil)
        paused.enabled = false
        XCTAssertNil(scheduleNextRun(paused, now: now, calendar: mondayFirst))
        let future = makeSchedule(kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z")
        XCTAssertEqual(scheduleNextRun(future, now: now, calendar: mondayFirst), try date("2026-12-31T10:00:00Z"))
        var ran = future
        ran.lastSlot = "2026-12-31T10:00:00Z"
        XCTAssertNil(scheduleNextRun(ran, now: now, calendar: mondayFirst))
        let past = makeSchedule(kind: .once, cron: nil, runAt: "2026-12-01T10:00:00Z")
        XCTAssertNil(scheduleNextRun(past, now: now, calendar: mondayFirst))
    }

    func testStatusSaysNextRunPausedAndFailures() throws {
        let now = try date("2026-12-09T12:00:00Z")
        var schedule = makeSchedule(kind: .cron, cron: "0 9 * * *", runAt: nil)
        XCTAssertEqual(scheduleStatusText(schedule, now: now, calendar: mondayFirst, locale: english), "Next: Thu 10 Dec, 9:00\u{202F}AM")
        schedule.consecutiveFailures = 2
        XCTAssertEqual(
            scheduleStatusText(schedule, now: now, calendar: mondayFirst, locale: english),
            "Next: Thu 10 Dec, 9:00\u{202F}AM · Last run didn’t finish"
        )
        schedule.enabled = false
        XCTAssertEqual(scheduleStatusText(schedule, now: now, calendar: mondayFirst, locale: english), "Paused")
        let custom = makeSchedule(kind: .cron, cron: "*/30 * * * *", runAt: nil)
        XCTAssertNil(scheduleStatusText(custom, now: now, calendar: mondayFirst, locale: english))
    }

    func testScheduleDecodesConsecutiveFailures() throws {
        let json = #"{"id":"s1","goal_id":null,"prompt":"Plan","kind":"cron","cron":"0 9 * * *","#
            + #""run_at":null,"timezone":"UTC","needs_desktop":false,"approval_mode":"ask_risky","#
            + #""provider":"claude-subscription","enabled":true,"last_slot":null,"#
            + #""created_at":"2026-12-10T03:30:15Z","consecutive_failures":3}"#
        let decoded = try JSONDecoder().decode(Schedule.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.consecutiveFailures, 3)
    }

    // MARK: - Helpers

    private func date(_ text: String) throws -> Date {
        try XCTUnwrap(parseISO8601Date(text))
    }
}

/// A stored schedule for the schedule tests, in UTC and Ask Risky.
func makeSchedule(kind: ScheduleKind, cron: String?, runAt: String?, prompt: String = "Check the inbox") -> Schedule {
    Schedule(
        id: "s1", goalID: nil, prompt: prompt, kind: kind, cron: cron, runAt: runAt, timezone: "UTC",
        needsDesktop: false, approvalMode: .askRisky, provider: .claudeSubscription, enabled: true,
        lastSlot: nil, createdAt: "2026-12-10T03:30:15Z", blocked: nil
    )
}
