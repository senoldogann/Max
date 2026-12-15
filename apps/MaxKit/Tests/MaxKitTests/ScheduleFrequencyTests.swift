import Foundation
import XCTest
@testable import MaxKit

/// The high-token mark (task 246): a cron whose slots can land less
/// than an hour apart, in the row and the editor on both apps.
final class ScheduleFrequencyTests: XCTestCase {

    func testMoreOftenThanHourlyIsHighToken() {
        for cron in [
            "* * * * *", "*/15 * * * *", "*/59 * * * *", "0,30 9 * * *",
            "0,59 9 * * 1", "0-30/15 * * * *", "5/20 * * * *",
            "0,50 0,23 * * *",
            // A step past Int's range clamps to the field's width
            // instead of reading as unparseable: {0, 30} at 9.
            "0,30/99999999999999999999999 9 * * *",
        ] {
            XCTAssertTrue(scheduleCronIsHighToken(cron), cron)
        }
    }

    func testHourlyOrSlowerIsNotHighToken() {
        for cron in [
            "0 * * * *", "30 * * * *", "0 */2 * * *", "0 9 * * 1-5",
            "0 9 1 * *", "0 9,21 * * *", "30 0,23 * * *",
            // Exactly an hour apart is once an hour, not more often.
            "0 9,10 * * *", "30 9-10 * * *",
            // 23:15 to 00:15 across midnight is exactly an hour.
            "15 0,23 * * *", "15 0,23 * * 1",
            // Int.max as a step clamps instead of overflowing
            // stride: minute 5 of every hour, exactly hourly.
            "5/9223372036854775807 * * * *",
        ] {
            XCTAssertFalse(scheduleCronIsHighToken(cron), cron)
        }
    }

    func testMissingOrUnparseableCronIsNotHighToken() {
        XCTAssertFalse(scheduleCronIsHighToken(nil))
        for cron in [
            "", "nonsense", "* * * *", "*/0 * * * *", "60 * * * *",
            "0 24 * * *", "30-10 * * * *", "0 9 * * MON", "+5 * * * *",
            "0,,30 * * * *",
        ] {
            XCTAssertFalse(scheduleCronIsHighToken(cron), cron)
        }
    }

    func testOnlyCronSchedulesAreMarked() {
        XCTAssertTrue(scheduleIsHighToken(schedule(kind: .cron, cron: "*/15 * * * *")))
        XCTAssertFalse(scheduleIsHighToken(schedule(kind: .cron, cron: "0 9 * * *")))
        XCTAssertFalse(scheduleIsHighToken(schedule(kind: .once, cron: "*/15 * * * *")))
    }

    func testDraftWarnsOnlyWhileTheCustomCronStands() {
        var draft = ScheduleDraft.new(
            now: Date(timeIntervalSince1970: 0), calendar: Calendar(identifier: .gregorian)
        )
        XCTAssertFalse(draft.isHighToken)
        draft.repeats = .custom
        draft.customCron = "*/15 * * * *"
        XCTAssertTrue(draft.isHighToken)
        draft.repeats = .daily
        XCTAssertFalse(draft.isHighToken)
    }

    private func schedule(kind: ScheduleKind, cron: String?) -> Schedule {
        Schedule(
            id: "s1", goalID: nil, prompt: "Check the inbox", kind: kind,
            cron: cron, runAt: nil, timezone: "Europe/Helsinki", needsDesktop: false,
            approvalMode: .askRisky, provider: .claudeSubscription,
            enabled: true, lastSlot: nil, createdAt: "2026-12-10T03:30:15Z",
            blocked: nil
        )
    }
}
