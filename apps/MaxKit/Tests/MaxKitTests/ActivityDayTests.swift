import Foundation
import XCTest
@testable import MaxKit

final class ActivityDayTests: XCTestCase {

    func testRowsGroupUnderTheirCalendarDayInArrivalOrder() throws {
        let items = try ["2026-12-10T11:00:00+00:00", "2026-12-10T08:00:00+00:00", "2026-12-09T22:00:00+00:00"]
            .enumerated()
            .map { index, time in
                ActivityItem(
                    id: "\(index)", conversationID: "c", kind: .chat, title: "t", titleKind: .prompt,
                    detail: "", icon: .chat, time: try isoDate(time), approvalID: nil,
                    state: .finished, approvalSummary: nil
                )
            }
        let days = activityDays(items, calendar: calendar)
        XCTAssertEqual(days.map { $0.items.map(\.id) }, [["0", "1"], ["2"]])
        XCTAssertEqual(days.first?.start, try isoDate("2026-12-10T00:00:00+00:00"))
        XCTAssertEqual(activityDays([], calendar: calendar), [])
    }

    /// The Mac pages group feed posts and ideas by day with the same
    /// headers; ideas arrive in the engine's order, so a day whose
    /// rows arrive apart still forms one group and no header repeats.
    func testDayGroupsMergeADayWhoseRowsArriveApart() throws {
        let rows = try [
            ("a", "2026-12-10T11:00:00+00:00"), ("b", "2026-12-09T22:00:00+00:00"),
            ("c", "2026-12-10T08:00:00+00:00"),
        ].map { id, time in (id: id, time: try isoDate(time)) }
        let groups = maxDayGroups(rows, calendar: calendar) { $0.time }
        XCTAssertEqual(groups.map { $0.items.map { $0.id } }, [["a", "c"], ["b"]])
        XCTAssertEqual(groups.first?.start, try isoDate("2026-12-10T00:00:00+00:00"))
        XCTAssertTrue(maxDayGroups([Date](), calendar: calendar) { $0 }.isEmpty)
    }

    func testDayTitlesReadTodayYesterdayThenTheDate() throws {
        let now = try isoDate("2026-12-10T12:00:00+00:00")
        func title(_ time: String, _ locale: String) throws -> String {
            try activityDayTitle(isoDate(time), now: now, calendar: calendar, locale: Locale(identifier: locale))
        }
        XCTAssertEqual(try title("2026-12-10T00:00:00+00:00", "en_US"), "Today")
        XCTAssertEqual(try title("2026-12-10T00:00:00+00:00", "tr"), "Bugün")
        XCTAssertEqual(try title("2026-12-09T00:00:00+00:00", "en_US"), "Yesterday")
        XCTAssertEqual(try title("2026-12-09T00:00:00+00:00", "tr"), "Dün")
        XCTAssertEqual(try title("2026-11-01T00:00:00+00:00", "en_US"), "1 November")
        XCTAssertEqual(try title("2026-11-01T00:00:00+00:00", "tr"), "1 Kasım")
        XCTAssertEqual(try title("2025-11-01T00:00:00+00:00", "en_US"), "1 November 2025")
    }

    func testRowTimeIsTheTwentyFourHourClock() throws {
        XCTAssertEqual(
            activityRowTimeText(
                try isoDate("2026-12-10T14:05:00+00:00"), calendar: calendar, locale: Locale(identifier: "en_US")
            ),
            "14:05"
        )
    }

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC") ?? TimeZone(secondsFromGMT: 0) ?? .gmt
        return calendar
    }
}
