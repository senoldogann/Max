import Foundation
import XCTest

@testable import MaxKit

/// Found by dot's audit of main d7a237a5 (task 761): a lost create
/// response and an identical retry made two schedules, because every
/// send was a new create.
final class ScheduleCreateIntentTests: XCTestCase {
    private let spec = ScheduleSpec(
        goalID: nil, prompt: "Water the plants", kind: .once, cron: nil,
        runAt: "2026-12-17T09:00:00Z", timezone: "Europe/Helsinki", needsDesktop: false,
        approvalMode: .askRisky, provider: nil, enabled: true
    )

    func testAnExactRetryReusesThePendingIntent() {
        let first = scheduleCreateIntent(for: spec, pending: nil, newID: UUID.init)
        let retry = scheduleCreateIntent(for: spec, pending: first) {
            XCTFail("an exact retry must not draw a new id")
            return UUID()
        }
        XCTAssertEqual(retry.id, first.id)
    }

    func testAChangedSpecGetsANewIntent() {
        let first = scheduleCreateIntent(for: spec, pending: nil, newID: UUID.init)
        var other = spec
        other.prompt = "Feed the cat"
        XCTAssertNotEqual(scheduleCreateIntent(for: other, pending: first, newID: UUID.init).id, first.id)
    }

    func testWithoutAPendingIntentTheSameSpecIsANewCreate() {
        let first = scheduleCreateIntent(for: spec, pending: nil, newID: UUID.init)
        let again = scheduleCreateIntent(for: spec, pending: nil, newID: UUID.init)
        XCTAssertNotEqual(again.id, first.id)
    }
}
