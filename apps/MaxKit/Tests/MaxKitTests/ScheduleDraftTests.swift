import Foundation
import XCTest
@testable import MaxKit

/// The editor's draft: the create body, the edit patch (only what changed,
/// a custom cron never sent back), the kind switch on the wire, and the
/// content a Full Auto edit proof signs.
final class ScheduleDraftTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!
    private let helsinki = TimeZone(identifier: "Europe/Helsinki")!

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = utc
        return calendar
    }

    private var now: Date { parseISO8601Date("2026-12-09T12:00:00Z")! }

    // MARK: - New

    func testNewDraftStartsDailyAtNine() {
        let draft = ScheduleDraft.new(now: now, calendar: calendar)
        XCTAssertEqual(draft.repeats, .daily)
        XCTAssertEqual(draft.hour, 9)
        XCTAssertEqual(draft.minute, 0)
        XCTAssertEqual(draft.weekdays, [3])
        XCTAssertEqual(draft.dayOfMonth, 9)
        XCTAssertEqual(draft.problem(now: now), .noPrompt)
        XCTAssertNil(draft.spec(now: now, timeZone: utc))
    }

    func testSpecSendsTheCronInThisDevicesZone() throws {
        var draft = ScheduleDraft.new(now: now, calendar: calendar)
        draft.prompt = "  Sum up my unread email \n"
        draft.repeats = .weekly
        draft.weekdays = [1, 3]
        let spec = try XCTUnwrap(draft.spec(now: now, timeZone: helsinki))
        XCTAssertEqual(spec.prompt, "Sum up my unread email")
        XCTAssertEqual(spec.kind, .cron)
        XCTAssertEqual(spec.cron, "0 9 * * 1,3")
        XCTAssertNil(spec.runAt)
        XCTAssertEqual(spec.timezone, "Europe/Helsinki")
        XCTAssertNil(spec.goalID)
        XCTAssertFalse(spec.needsDesktop)
        XCTAssertEqual(spec.approvalMode, .askRisky)
        XCTAssertNil(spec.provider)
        XCTAssertTrue(spec.enabled)
    }

    func testSpecForOnceSendsTheTimeWithItsOffset() throws {
        var draft = ScheduleDraft.new(now: now, calendar: calendar)
        draft.prompt = "Plan the week"
        draft.repeats = .once
        draft.runAt = try XCTUnwrap(parseISO8601Date("2026-12-31T10:00:00Z"))
        let spec = try XCTUnwrap(draft.spec(now: now, timeZone: helsinki))
        XCTAssertEqual(spec.kind, .once)
        XCTAssertNil(spec.cron)
        XCTAssertEqual(spec.runAt, "2026-12-31T12:00:00+02:00")
    }

    func testDraftsThatCannotBeSaved() {
        var draft = ScheduleDraft.new(now: now, calendar: calendar)
        draft.prompt = "Plan"
        draft.repeats = .weekly
        draft.weekdays = []
        XCTAssertEqual(draft.problem(now: now), .noDays)
        draft.repeats = .once
        draft.runAt = now.addingTimeInterval(-60)
        XCTAssertEqual(draft.problem(now: now), .pastTime)
        XCTAssertNil(draft.spec(now: now, timeZone: utc))
    }

    // MARK: - Editing

    func testEditingReadsTheStoredChoice() {
        let weekdays = ScheduleDraft.editing(
            makeSchedule(kind: .cron, cron: "30 7 * * 1-5", runAt: nil), now: now, calendar: calendar
        )
        XCTAssertEqual(weekdays.repeats, .weekdays)
        XCTAssertEqual(weekdays.hour, 7)
        XCTAssertEqual(weekdays.minute, 30)
        XCTAssertNil(weekdays.customCron)
        let monthly = ScheduleDraft.editing(
            makeSchedule(kind: .cron, cron: "0 8 31 * *", runAt: nil), now: now, calendar: calendar
        )
        XCTAssertEqual(monthly.repeats, .monthly)
        XCTAssertEqual(monthly.dayOfMonth, 31)
        let custom = ScheduleDraft.editing(
            makeSchedule(kind: .cron, cron: "*/30 * * * *", runAt: nil), now: now, calendar: calendar
        )
        XCTAssertEqual(custom.repeats, .custom)
        XCTAssertEqual(custom.customCron, "*/30 * * * *")
    }

    func testUnknownKindEditsOnlyThePrompt() throws {
        // A kind from a newer engine reads as custom, and an edit sends the
        // prompt alone, never a timing the editor cannot express.
        let stored = makeSchedule(kind: .unknown("interval"), cron: nil, runAt: nil)
        var draft = ScheduleDraft.editing(stored, now: now, calendar: calendar)
        XCTAssertEqual(draft.repeats, .custom)
        XCTAssertNil(draft.patch(for: stored, now: now, timeZone: utc))
        draft.prompt = "New prompt"
        let patch = try XCTUnwrap(draft.patch(for: stored, now: now, timeZone: utc))
        XCTAssertEqual(patch.prompt, "New prompt")
        XCTAssertNil(patch.kind)
        XCTAssertNil(scheduleNextRun(stored, now: now, calendar: calendar))
    }

    func testUnchangedEditSendsNothing() {
        let stored = makeSchedule(kind: .cron, cron: "0 9 * * 1,2,3,4,5", runAt: nil)
        let draft = ScheduleDraft.editing(stored, now: now, calendar: calendar)
        // The stored list form and the "1-5" the editor builds are one timing.
        XCTAssertNil(draft.patch(for: stored, now: now, timeZone: helsinki))
        let once = makeSchedule(kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z")
        XCTAssertNil(ScheduleDraft.editing(once, now: now, calendar: calendar).patch(for: once, now: now, timeZone: utc))
    }

    func testPromptEditKeepsTheTimingAndItsZone() throws {
        let stored = makeSchedule(kind: .cron, cron: "*/30 * * * *", runAt: nil)
        var draft = ScheduleDraft.editing(stored, now: now, calendar: calendar)
        draft.prompt = "Check the calendar"
        let patch = try XCTUnwrap(draft.patch(for: stored, now: now, timeZone: helsinki))
        XCTAssertEqual(patch.prompt, "Check the calendar")
        XCTAssertNil(patch.kind)
        XCTAssertNil(patch.cron)
        XCTAssertNil(patch.timezone)
        let object = try encoded(patch)
        XCTAssertEqual(Set(object.keys), ["prompt"])
    }

    func testPickingAChoiceReplacesACustomCronWhole() throws {
        let stored = makeSchedule(kind: .cron, cron: "*/30 * * * *", runAt: nil)
        var draft = ScheduleDraft.editing(stored, now: now, calendar: calendar)
        draft.repeats = .weekdays
        let patch = try XCTUnwrap(draft.patch(for: stored, now: now, timeZone: helsinki))
        XCTAssertNil(patch.prompt)
        XCTAssertEqual(patch.kind, .cron)
        XCTAssertEqual(patch.cron, "0 9 * * 1-5")
        XCTAssertEqual(patch.timezone, "Europe/Helsinki")
    }

    func testSwitchingKindsClearsTheOtherField() throws {
        let cron = makeSchedule(kind: .cron, cron: "0 9 * * *", runAt: nil)
        var toOnce = ScheduleDraft.editing(cron, now: now, calendar: calendar)
        toOnce.repeats = .once
        toOnce.runAt = try XCTUnwrap(parseISO8601Date("2026-12-31T10:00:00Z"))
        let oncePatch = try XCTUnwrap(toOnce.patch(for: cron, now: now, timeZone: utc))
        let onceBody = try encoded(oncePatch)
        XCTAssertEqual(onceBody["kind"] as? String, "once")
        XCTAssertTrue(onceBody["cron"] is NSNull)
        XCTAssertEqual(
            (onceBody["run_at"] as? String).flatMap(parseISO8601Date), parseISO8601Date("2026-12-31T10:00:00Z")
        )
        let merged = mergedScheduleContent(cron, oncePatch)
        XCTAssertNil(merged.cron)
        XCTAssertEqual(merged.kind, .once)
        XCTAssertTrue(merged.contentChanged)

        let once = makeSchedule(kind: .once, cron: nil, runAt: "2026-12-31T10:00:00Z")
        var toCron = ScheduleDraft.editing(once, now: now, calendar: calendar)
        toCron.repeats = .daily
        let cronPatch = try XCTUnwrap(toCron.patch(for: once, now: now, timeZone: utc))
        let cronBody = try encoded(cronPatch)
        XCTAssertEqual(cronBody["cron"] as? String, "0 9 * * *")
        XCTAssertTrue(cronBody["run_at"] is NSNull)
        XCTAssertNil(mergedScheduleContent(once, cronPatch).runAt)
    }

    // MARK: - Active switch

    func testActiveDefaultsOnAndTravelsInTheSpec() throws {
        var draft = ScheduleDraft.new(now: now, calendar: calendar)
        draft.prompt = "Check the inbox"
        XCTAssertTrue(draft.enabled)
        XCTAssertTrue(try XCTUnwrap(draft.spec(now: now, timeZone: utc)).enabled)

        draft.enabled = false
        XCTAssertFalse(try XCTUnwrap(draft.spec(now: now, timeZone: utc)).enabled)
    }

    func testActiveEditSendsOnlyTheEnabledField() throws {
        let stored = makeSchedule(kind: .cron, cron: "0 9 * * *", runAt: nil)
        var draft = ScheduleDraft.editing(stored, now: now, calendar: calendar)
        XCTAssertTrue(draft.enabled)
        draft.enabled = false
        let patch = try XCTUnwrap(draft.patch(for: stored, now: now, timeZone: utc))
        XCTAssertFalse(try XCTUnwrap(patch.enabled))
        XCTAssertNil(patch.prompt)
        XCTAssertNil(patch.kind)
        let object = try encoded(patch)
        XCTAssertEqual(Set(object.keys), ["enabled"])
        XCTAssertFalse(mergedScheduleContent(stored, patch).contentChanged)

        var disabled = stored
        disabled.enabled = false
        var resumed = ScheduleDraft.editing(disabled, now: now, calendar: calendar)
        XCTAssertFalse(resumed.enabled)
        resumed.enabled = true
        let resumedPatch = try XCTUnwrap(resumed.patch(for: disabled, now: now, timeZone: utc))
        XCTAssertTrue(try XCTUnwrap(resumedPatch.enabled))
        XCTAssertEqual(Set(try encoded(resumedPatch).keys), ["enabled"])
        XCTAssertNil(
            ScheduleDraft.editing(disabled, now: now, calendar: calendar)
                .patch(for: disabled, now: now, timeZone: utc)
        )
    }

    private func encoded(_ patch: SchedulePatch) throws -> [String: Any] {
        let data = try JSONEncoder().encode(patch)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }
}
