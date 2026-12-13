import Foundation
import SwiftUI
import XCTest
@testable import MaxKit

/// The weekday chips at the accessibility sizes, and the zone the row and
/// the editor share (task 306).
final class ScheduleWeekdayChipTests: XCTestCase {

    func testTheDefaultSizesKeepOneRowOfShortNames() {
        XCTAssertEqual(ScheduleWeekdayChipLayout.forTextSize(.large), .singleRow)
        XCTAssertEqual(ScheduleWeekdayChipLayout.forTextSize(.xxxLarge), .singleRow)
    }

    func testTheAccessibilitySizesListTheFullNames() {
        XCTAssertEqual(ScheduleWeekdayChipLayout.forTextSize(.accessibility1), .verticalList)
        XCTAssertEqual(ScheduleWeekdayChipLayout.forTextSize(.accessibility5), .verticalList)
    }

    func testEveryDayCarriesAFullNameInBothLanguages() {
        let english = scheduleWeekdays(calendar: .current, locale: Locale(identifier: "en_US"))
        let turkish = scheduleWeekdays(calendar: .current, locale: Locale(identifier: "tr"))
        for days in [english, turkish] {
            XCTAssertEqual(days.count, 7)
            XCTAssertEqual(Set(days.map(\.fullName)).count, 7)
            for day in days {
                XCTAssertFalse(day.fullName.isEmpty)
                XCTAssertGreaterThanOrEqual(day.fullName.count, day.shortName.count)
            }
        }
        XCTAssertTrue(turkish.contains { $0.fullName == "Pazartesi" })
    }

    /// A one-off made in another zone read 09:00 in the row and 08:00 in
    /// the editor: the row formats it in the schedule's zone and the
    /// editor's picker read this device's. Both now use the schedule's.
    func testTheRowAndTheEditorReadAOneOffInTheSameZone() {
        let schedule = Schedule(
            id: "s1", goalID: nil, prompt: "Check the inbox", kind: .once,
            cron: nil, runAt: "2026-12-31T09:00:00+03:00", timezone: "Europe/Istanbul",
            needsDesktop: false, approvalMode: .askRisky, provider: .claudeSubscription,
            enabled: true, lastSlot: nil, createdAt: "2026-12-10T03:30:15Z", blocked: nil
        )
        let zone = scheduleTimeZone(schedule)
        XCTAssertEqual(zone?.identifier, "Europe/Istanbul")
        let row = scheduleWhenText(
            schedule, calendar: Calendar(identifier: .gregorian),
            locale: Locale(identifier: "en_US")
        )
        XCTAssertTrue(row.contains("9:00"), row)

        let draft = ScheduleDraft.editing(schedule, now: .now, calendar: .current)
        var zoned = Calendar(identifier: .gregorian)
        zoned.timeZone = zone ?? .current
        XCTAssertEqual(zoned.component(.hour, from: draft.runAt), 9)
    }
}
