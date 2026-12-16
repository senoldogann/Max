import Foundation
import XCTest
@testable import MaxKitCore

/// The approval-history model (task 859): identical consecutive rows
/// collapse behind a ×N badge, days open sections, and every status
/// has a shape and a word of its own.
final class ApprovalHistoryModelTests: XCTestCase {

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? calendar.timeZone
        return calendar
    }

    private func approval(
        _ id: String,
        status: ApprovalStatus = .allowed,
        summary: String = "Send the water reminder",
        decidedAt: String? = "2026-12-16T08:30:00Z"
    ) -> Approval {
        Approval(
            id: id,
            runID: "run-\(id)",
            tool: "send_notification",
            category: .send,
            categories: [.send],
            summary: summary,
            status: status,
            createdAt: decidedAt ?? "2026-12-16T08:30:00Z",
            decidedAt: decidedAt,
            decidedByDevice: nil
        )
    }

    func testIdenticalConsecutiveApprovalsCollapseBehindABadge() {
        let sections = approvalHistorySections(
            [
                approval("a4", decidedAt: "2026-12-16T08:30:00Z"),
                approval("a3", decidedAt: "2026-12-16T07:30:00Z"),
                approval("a2", decidedAt: "2026-12-16T06:30:00Z"),
                approval("a1", decidedAt: "2026-12-16T05:30:00Z"),
            ],
            calendar: calendar
        )
        XCTAssertEqual(sections.count, 1)
        XCTAssertEqual(sections[0].groups.count, 1)
        XCTAssertEqual(sections[0].groups[0].count, 4)
        XCTAssertEqual(sections[0].groups[0].badgeText, "×4")
        XCTAssertEqual(sections[0].groups[0].representative?.id, "a4")
        XCTAssertEqual(
            sections[0].groups[0].approvals.map(\.id), ["a4", "a3", "a2", "a1"]
        )
    }

    func testASingleApprovalHasNoBadge() {
        let sections = approvalHistorySections([approval("a1")], calendar: calendar)
        XCTAssertEqual(sections[0].groups[0].count, 1)
        XCTAssertNil(sections[0].groups[0].badgeText)
    }

    func testIdenticalApprovalsApartFromEachOtherStaySeparate() {
        let sections = approvalHistorySections(
            [
                approval("a3"),
                approval("a2", summary: "Open the appointment page"),
                approval("a1"),
            ],
            calendar: calendar
        )
        XCTAssertEqual(sections[0].groups.map(\.count), [1, 1, 1])
    }

    func testADifferentStatusNeverJoinsTheGroup() {
        let sections = approvalHistorySections(
            [approval("a2"), approval("a1", status: .denied)],
            calendar: calendar
        )
        XCTAssertEqual(sections[0].groups.map(\.count), [1, 1])
    }

    func testDaysOpenSectionsNewestFirst() {
        let sections = approvalHistorySections(
            [
                approval("a3", summary: "Today", decidedAt: "2026-12-16T09:41:00Z"),
                approval("a2", summary: "Yesterday late", decidedAt: "2026-12-15T22:14:00Z"),
                approval("a1", summary: "Yesterday early", decidedAt: "2026-12-15T15:47:00Z"),
            ],
            calendar: calendar
        )
        XCTAssertEqual(sections.count, 2)
        XCTAssertEqual(
            sections[0].day, calendar.date(from: DateComponents(year: 2026, month: 12, day: 16))
        )
        XCTAssertEqual(sections[0].groups.count, 1)
        XCTAssertEqual(
            sections[1].day, calendar.date(from: DateComponents(year: 2026, month: 12, day: 15))
        )
        XCTAssertEqual(sections[1].groups.count, 2)
    }

    func testAGroupNeverCrossesMidnight() {
        let sections = approvalHistorySections(
            [
                approval("a2", decidedAt: "2026-12-16T00:30:00Z"),
                approval("a1", decidedAt: "2026-12-15T23:30:00Z"),
            ],
            calendar: calendar
        )
        XCTAssertEqual(sections.count, 2)
        XCTAssertEqual(sections.map { $0.groups[0].count }, [1, 1])
    }

    func testAnUnparseableStampGetsAnUndatedSection() {
        let broken = approval("a1", decidedAt: "not-a-date")
        let sections = approvalHistorySections([broken], calendar: calendar)
        XCTAssertEqual(sections.count, 1)
        XCTAssertNil(sections[0].day)
        XCTAssertEqual(sections[0].groups[0].representative?.id, "a1")
    }

    func testAnEmptyHistoryHasNoSections() {
        XCTAssertTrue(approvalHistorySections([], calendar: calendar).isEmpty)
    }

    func testEveryStatusHasItsOwnShapeAndWord() {
        let allowed = ApprovalHistoryStatusMark(status: .allowed)
        XCTAssertEqual(allowed.shape, .filledCircle)
        XCTAssertEqual(allowed.wordKey, "Allowed")
        let denied = ApprovalHistoryStatusMark(status: .denied)
        XCTAssertEqual(denied.shape, .filledDiamond)
        XCTAssertEqual(denied.wordKey, "Denied")
        let expired = ApprovalHistoryStatusMark(status: .expired)
        XCTAssertEqual(expired.shape, .dashedRing)
        XCTAssertEqual(expired.wordKey, "Expired")
        let pending = ApprovalHistoryStatusMark(status: .pending)
        XCTAssertEqual(pending.shape, .hollowCircle)
        XCTAssertEqual(pending.wordKey, "Pending")
        let unknown = ApprovalHistoryStatusMark(status: .unknown("later"))
        XCTAssertEqual(unknown.shape, .hollowCircle)
        XCTAssertEqual(unknown.wordKey, "Unknown")
    }
}
