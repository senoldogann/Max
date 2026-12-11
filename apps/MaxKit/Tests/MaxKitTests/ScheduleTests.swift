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

    func testUnrecognisedCronStaysRaw() {
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "*/15 * * * *", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "*/15 * * * *"
        )
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "0 9 1 * *", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "0 9 1 * *"
        )
        XCTAssertEqual(
            subtitle(schedule(kind: .cron, cron: "0 9 * * 1-3", runAt: nil, goalID: nil, timezone: "Europe/Istanbul"), goals: []),
            "0 9 * * 1-3"
        )
    }

    func testOnceReadsInTheScheduleTimezone() {
        // 10:00 UTC is 12:00 in Europe/Helsinki in December.
        let once = schedule(
            kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z",
            goalID: nil, timezone: "Europe/Helsinki"
        )
        XCTAssertEqual(subtitle(once, goals: []), "Once on 31 Dec 2026 at 12:00")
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
            "Needs claude-api; Max runs opencode-go."
        )
        XCTAssertEqual(
            scheduleBlockedLine(decoded.blocked, locale: Locale(identifier: "tr_TR")),
            "claude-api gerekiyor; Max şu an opencode-go kullanıyor."
        )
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

    func testErrorMessageShowsThe422Detail() {
        let body = #"{"detail":[{"type":"value_error","loc":["body","cron"],"#
            + #""msg":"Use a valid five-field cron expression.","input":"nope"}]}"#
        let error = MaxClientError.http(statusCode: 422, body: body)
        XCTAssertEqual(
            scheduleErrorMessage(for: error),
            "Use a valid five-field cron expression."
        )
    }

    func testErrorMessageShowsAStringDetail() {
        let error = MaxClientError.http(
            statusCode: 404, body: #"{"detail":"Schedule not found"}"#
        )
        XCTAssertEqual(scheduleErrorMessage(for: error), "Schedule not found")
    }
}
