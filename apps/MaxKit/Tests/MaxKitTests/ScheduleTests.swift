import Foundation
import XCTest
@testable import MaxKit

/// The pure schedule words and glyphs, the patch and spec encoding, and
/// maxd's 422 detail as the screen shows it.
final class ScheduleTests: XCTestCase {

    private func schedule(
        kind: ScheduleKind, cron: String?, runAt: String?,
        goalID: String?, timezone: String
    ) -> Schedule {
        Schedule(
            id: "s1", goalID: goalID, prompt: "Check the inbox", kind: kind,
            cron: cron, runAt: runAt, timezone: timezone, needsDesktop: false,
            approvalMode: .fullAuto, provider: .claudeSubscription,
            enabled: true, lastSlot: nil, createdAt: "2026-12-10T03:30:15Z",
            blocked: nil
        )
    }

    private func subtitle(_ schedule: Schedule, goals: [Goal]) -> String {
        scheduleSubtitle(
            schedule, goals: goals,
            calendar: Calendar(identifier: .gregorian),
            locale: Locale(identifier: "en_US")
        )
    }

    // MARK: - Subtitle

    func testWeekdayCronReadsAsWords() {
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "0 9 * * 1-5", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "Weekdays at 09:00"
        )
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "30 17 * * 1,2,3,4,5", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "Weekdays at 17:30"
        )
    }

    func testEveryDayWeekendAndSingleDayCronReadAsWords() {
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "15 8 * * *", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "Every day at 08:15"
        )
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "0 10 * * 0,6", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "Weekends at 10:00"
        )
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "0 10 * * 1", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "Mondays at 10:00"
        )
    }

    func testMinuteHourAndMonthCronReadAsWords() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let expected: [(String, String, String)] = [
            ("* * * * *", "Every minute", "Her dakika"),
            ("*/1 * * * *", "Every minute", "Her dakika"),
            ("*/15 * * * *", "Every 15 minutes", "15 dakikada bir"),
            ("0 * * * *", "Every hour", "Her saat başı"),
            ("30 * * * *", "Every hour at 30 min past", "Her saat başını 30 geçe"),
            ("0 */2 * * *", "Every 2 hours", "2 saatte bir"),
            ("0 9 1 * *", "Monthly on day 1 at 09:00", "Her ayın 1. günü, saat 09:00"),
            ("15 8 * * *", "Every day at 08:15", "Her gün saat 08:15"),
        ]
        for (cron, englishText, turkishText) in expected {
            XCTAssertEqual(cronSubtitle(cron, locale: english), englishText, cron)
            XCTAssertEqual(cronSubtitle(cron, locale: turkish), turkishText, cron)
        }
    }

    func testUnrecognisedCronReadsAsCustomNeverRaw() {
        for cron in ["0 9 * * 1-3", "*/15 9 * * *", "0 9 1 6 *", "nonsense", "0 0 32 * *"] {
            XCTAssertEqual(cronSubtitle(cron, locale: Locale(identifier: "en_US")), "Custom schedule", cron)
        }
        XCTAssertEqual(cronSubtitle("0 9 * * 1-3", locale: Locale(identifier: "tr")), "Özel zamanlama")
        XCTAssertEqual(cronSubtitle(nil, locale: Locale(identifier: "en_US")), "Repeats")
    }

    func testOnceReadsInTheScheduleTimezone() {
        // 10:00 UTC is 12:00 in Europe/Helsinki in December.
        let once = schedule(
            kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z",
            goalID: nil, timezone: "Europe/Helsinki"
        )
        XCTAssertEqual(subtitle(once, goals: []), "Once · 31 Dec 2026 at 12:00")
        XCTAssertEqual(
            scheduleSubtitle(
                once, goals: [], calendar: Calendar(identifier: .gregorian), locale: Locale(identifier: "tr")
            ),
            "Bir kez · 31 Ara 2026, saat 12:00"
        )
    }

    // MARK: - Create sheet

    func testFrequencyBuildsItsCron() {
        XCTAssertNil(scheduleCron(frequency: .once, hour: 9, minute: 30, weekday: 1))
        XCTAssertEqual(scheduleCron(frequency: .daily, hour: 9, minute: 30, weekday: 1), "30 9 * * *")
        XCTAssertEqual(scheduleCron(frequency: .weekdays, hour: 18, minute: 5, weekday: 1), "5 18 * * 1-5")
        XCTAssertEqual(scheduleCron(frequency: .weekly, hour: 7, minute: 0, weekday: 0), "0 7 * * 0")
        XCTAssertEqual(scheduleCron(frequency: .hourly, hour: 7, minute: 45, weekday: 3), "0 * * * *")
        // Every built cron reads back as words, never "Custom schedule".
        for frequency in ScheduleFrequency.allCases where frequency != .once {
            let cron = scheduleCron(frequency: frequency, hour: 9, minute: 0, weekday: 3)
            XCTAssertNotEqual(cronSubtitle(cron, locale: Locale(identifier: "en_US")), "Custom schedule")
        }
    }

    func testWeekdaysFollowTheCalendarWeekInTheLocale() throws {
        var monday = Calendar(identifier: .gregorian)
        monday.firstWeekday = 2
        let turkish = scheduleWeekdays(calendar: monday, locale: Locale(identifier: "tr"))
        XCTAssertEqual(turkish.map(\.cronValue), [1, 2, 3, 4, 5, 6, 0])
        XCTAssertEqual(turkish.first?.shortName, "Pzt")
        var sunday = Calendar(identifier: .gregorian)
        sunday.firstWeekday = 1
        let english = scheduleWeekdays(calendar: sunday, locale: Locale(identifier: "en_US"))
        XCTAssertEqual(english.map(\.cronValue), [0, 1, 2, 3, 4, 5, 6])
        XCTAssertEqual(english.map(\.shortName).first, "Sun")
        let wednesday = try isoDate("2026-12-09T12:00:00+00:00")
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        XCTAssertEqual(scheduleCronWeekday(wednesday, calendar: utc), 3)
    }

    func testFrequencyLabels() {
        XCTAssertEqual(
            ScheduleFrequency.allCases.map { scheduleFrequencyLabel($0, locale: Locale(identifier: "tr")) },
            ["Bir kez", "Her gün", "Hafta içi", "Haftada bir", "Her saat başı"]
        )
    }

    func testSubtitleAddsTheLinkedGoalTitle() {
        let goal = Goal(
            id: "g1", title: "Keep the inbox under 20 unread",
            category: "Work", status: .tracking, progressNote: "",
            createdAt: "2026-12-10T03:30:15Z"
        )
        let linked = schedule(
            kind: .cron, cron: "0 9 * * 1-5", runAt: nil, goalID: "g1",
            timezone: "Europe/Istanbul"
        )
        XCTAssertEqual(
            subtitle(linked, goals: [goal]),
            "Weekdays at 09:00 · Keep the inbox under 20 unread"
        )
        // A goal the list does not hold adds nothing.
        XCTAssertEqual(subtitle(linked, goals: []), "Weekdays at 09:00")
    }

    // MARK: - Glyph

    func testGlyphFollowsTheKind() {
        XCTAssertEqual(
            scheduleGlyph(schedule(kind: .cron, cron: "0 9 * * *", runAt: nil, goalID: nil, timezone: "Europe/Istanbul")),
            .clockThree
        )
        XCTAssertEqual(
            scheduleGlyph(
                schedule(
                    kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z",
                    goalID: nil, timezone: "Europe/Istanbul"
                )
            ),
            .calendar
        )
    }

    // MARK: - Encoding requests

    func testSchedulePatchSendsOnlySetFields() throws {
        let patch = SchedulePatch(
            goalID: nil, prompt: nil, kind: nil, cron: nil, runAt: nil,
            timezone: nil, needsDesktop: nil, approvalMode: nil,
            provider: nil, enabled: false
        )
        let data = try JSONEncoder().encode(patch)
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Bool]
        XCTAssertEqual(object, ["enabled": false])
    }

    /// Task 278: the session signs only when the merged content
    /// changes; re-saving the same prompt, cron or instant (at
    /// another offset) and disabling change no content.
    func testMergedScheduleContentDetectsContentEdits() {
        let stored = schedule(
            kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z",
            goalID: nil, timezone: "Europe/Helsinki"
        )
        func patch(
            prompt: String? = nil, runAt: String? = nil, enabled: Bool? = nil
        ) -> SchedulePatch {
            SchedulePatch(
                goalID: nil, prompt: prompt, kind: nil, cron: nil, runAt: runAt,
                timezone: nil, needsDesktop: nil, approvalMode: nil,
                provider: nil, enabled: enabled
            )
        }
        XCTAssertTrue(
            mergedScheduleContent(stored, patch(prompt: "Other")).contentChanged
        )
        XCTAssertFalse(
            mergedScheduleContent(stored, patch(prompt: "  Check the inbox "))
                .contentChanged
        )
        XCTAssertFalse(
            mergedScheduleContent(stored, patch(runAt: "2026-12-31T12:00:00+02:00"))
                .contentChanged
        )
        XCTAssertTrue(
            mergedScheduleContent(stored, patch(runAt: "2026-12-31T11:00:00Z"))
                .contentChanged
        )
        XCTAssertFalse(
            mergedScheduleContent(stored, patch(enabled: false)).contentChanged
        )
    }

    func testScheduleSpecOmitsProviderAndAsksRisky() throws {
        let spec = ScheduleSpec(
            goalID: nil, prompt: "Plan the week", kind: .once, cron: nil,
            runAt: "2026-12-31T12:00:00+02:00", timezone: "Europe/Helsinki",
            needsDesktop: true, approvalMode: .askRisky,
            provider: nil, enabled: true
        )
        let data = try JSONEncoder().encode(spec)
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        XCTAssertEqual(object?["prompt"] as? String, "Plan the week")
        XCTAssertEqual(object?["kind"] as? String, "once")
        XCTAssertEqual(object?["run_at"] as? String, "2026-12-31T12:00:00+02:00")
        XCTAssertEqual(object?["timezone"] as? String, "Europe/Helsinki")
        XCTAssertEqual(object?["needs_desktop"] as? Bool, true)
        XCTAssertEqual(object?["approval_mode"] as? String, "ask_risky")
        XCTAssertNil(object?["provider"])
        XCTAssertEqual(object?["enabled"] as? Bool, true)
        XCTAssertTrue(object?["goal_id"] is NSNull)
        XCTAssertTrue(object?["cron"] is NSNull)
    }

    func testScheduleDecodesBlockedAndOlderEngineWithoutIt() throws {
        let base = #"{"id":"s1","goal_id":null,"prompt":"Plan","kind":"cron","#
            + #""cron":"0 9 * * *","run_at":null,"timezone":"Europe/Helsinki","#
            + #""needs_desktop":false,"approval_mode":"ask_risky","#
            + #""provider":"claude-api","enabled":true,"last_slot":null,"#
            + #""created_at":"2026-12-10T03:30:15Z""#
        let older = try JSONDecoder().decode(Schedule.self, from: Data((base + "}").utf8))
        XCTAssertNil(older.blocked)
        let decoded = try JSONDecoder().decode(
            Schedule.self,
            from: Data(
                (base
                    + #","blocked":{"kind":"provider_mismatch","provider":"claude-api","#
                    + #""configured_provider":"opencode-go"}}"#)
                    .utf8
            )
        )
        XCTAssertEqual(
            decoded.blocked,
            ScheduleBlocked(
                kind: "provider_mismatch", provider: "claude-api",
                configuredProvider: "opencode-go"
            )
        )
        XCTAssertEqual(
            scheduleBlockedLine(decoded.blocked, locale: Locale(identifier: "en_US")),
            "Made for Claude API, but Max now uses OpenCode Go. It runs again when you switch back."
        )
        XCTAssertEqual(
            scheduleBlockedLine(decoded.blocked, locale: Locale(identifier: "tr_TR")),
            "Claude API için kuruldu ama Max şu an OpenCode Go kullanıyor. Geri geçtiğinde yeniden çalışır."
        )
        XCTAssertEqual(scheduleProviderName("claude-subscription"), "Claude")
        XCTAssertEqual(scheduleProviderName("some-new-provider"), "some-new-provider")
        XCTAssertNil(scheduleBlockedLine(nil, locale: Locale(identifier: "en_US")))
        XCTAssertNil(
            scheduleBlockedLine(
                ScheduleBlocked(
                    kind: "something_new", provider: "claude-api",
                    configuredProvider: "opencode-go"
                ),
                locale: Locale(identifier: "en_US")
            )
        )
    }

    func testRunAtStringCarriesTheOffset() throws {
        let timeZone = try XCTUnwrap(TimeZone(identifier: "Europe/Helsinki"))
        // 10:00 UTC on 31 Dec 2026.
        let date = Date(timeIntervalSince1970: 1_798_711_200)
        XCTAssertEqual(
            scheduleRunAtString(date, timeZone: timeZone),
            "2026-12-31T12:00:00+02:00"
        )
    }

    // MARK: - Default one-off time

    func testDefaultOnceRunAtIsAnHourLaterRoundedUpToFiveMinutes() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        func date(_ hour: Int, _ minute: Int, _ second: Int) throws -> Date {
            try XCTUnwrap(calendar.date(from: DateComponents(
                year: 2026, month: 12, day: 10,
                hour: hour, minute: minute, second: second
            )))
        }
        // Exactly on a five-minute mark stays; anything past it rounds up,
        // across the hour when needed.
        XCTAssertEqual(
            defaultOnceRunAt(now: try date(9, 0, 0), calendar: calendar),
            try date(10, 0, 0)
        )
        XCTAssertEqual(
            defaultOnceRunAt(now: try date(9, 2, 30), calendar: calendar),
            try date(10, 5, 0)
        )
        XCTAssertEqual(
            defaultOnceRunAt(now: try date(9, 0, 1), calendar: calendar),
            try date(10, 5, 0)
        )
        XCTAssertEqual(
            defaultOnceRunAt(now: try date(9, 57, 0), calendar: calendar),
            try date(11, 0, 0)
        )
    }

    // MARK: - Errors

    func testARefusedWriteReadsAsOnePlainSentenceNeverTheEngineDetail() {
        let body = #"{"detail":[{"type":"value_error","loc":["body","cron"],"#
            + #""msg":"Use a valid five-field cron expression.","input":"nope"}]}"#
        let error = MaxClientError.http(statusCode: 422, body: body)
        XCTAssertEqual(
            scheduleErrorMessage(for: error),
            String(localized: "Max couldn’t save this schedule. Check it and try again.", bundle: .module)
        )
    }

    func testTheFloorAndCapRefusalsReadInTheOwnersLanguage() {
        let floor = MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":[{"type":"cron_too_frequent","loc":["body","cron"],"#
                + #""msg":"Schedule at least 15 minutes between runs.","input":"* * * * *"}]}"#
        )
        XCTAssertEqual(
            scheduleErrorMessage(for: floor, locale: Locale(identifier: "en_US")),
            "Schedules need at least 15 minutes between runs."
        )
        XCTAssertEqual(
            scheduleErrorMessage(for: floor, locale: Locale(identifier: "tr")),
            "Zamanlamaların çalışmaları arasında en az 15 dakika olmalı."
        )
        let cap = MaxClientError.http(
            statusCode: 422,
            body: #"{"detail":[{"type":"too_many_enabled_schedules","loc":["body","enabled"],"#
                + #""msg":"You can have at most 20 schedules on at once."}]}"#
        )
        XCTAssertEqual(
            scheduleErrorMessage(for: cap, locale: Locale(identifier: "en_US")),
            "You can have at most 20 schedules on at once. Turn one off first."
        )
        XCTAssertEqual(
            scheduleErrorMessage(for: cap, locale: Locale(identifier: "tr")),
            "Aynı anda en fazla 20 zamanlama açık olabilir. Önce birini kapat."
        )
    }

    func testOtherFailuresReadAsTheOwnerFacingText() {
        let error = MaxClientError.http(
            statusCode: 404, body: #"{"detail":"Schedule not found"}"#
        )
        XCTAssertEqual(scheduleErrorMessage(for: error), ownerFacingText(for: .notFound))
        let gateway = MaxClientError.http(statusCode: 502, body: "")
        XCTAssertEqual(scheduleErrorMessage(for: gateway), ownerFacingText(for: .macNotAnswering))
    }
}
