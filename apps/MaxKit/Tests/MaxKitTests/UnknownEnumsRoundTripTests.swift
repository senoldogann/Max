import Foundation
import XCTest
@testable import MaxKit

/// A value the apps send back encodes its original raw value, never the
/// literal string "unknown", and unknown values read neutrally in the UI.
final class UnknownEnumsRoundTripTests: XCTestCase {

    private func encode<T: Encodable>(_ value: T) throws -> String {
        String(data: try JSONEncoder().encode(value), encoding: .utf8) ?? ""
    }

    // MARK: - Unknown values round-trip, never as "unknown"

    func testUnknownValuesEncodeTheirOriginalRawValue() throws {
        XCTAssertEqual(try encode(FeedStatus.unknown("skipped")), "\"skipped\"")
        XCTAssertEqual(try encode(FeedTitleKind.unknown("named")), "\"named\"")
        XCTAssertEqual(try encode(IdeaKind.unknown("goal")), "\"goal\"")
        XCTAssertEqual(try encode(GoalStatus.unknown("paused")), "\"paused\"")
        XCTAssertEqual(try encode(ScheduleKind.unknown("yearly")), "\"yearly\"")
        XCTAssertEqual(try encode(ApprovalMode.unknown("sometimes")), "\"sometimes\"")
        XCTAssertEqual(try encode(ProviderName.unknown("other")), "\"other\"")
        XCTAssertEqual(try encode(ConversationOrigin.unknown("kiosk")), "\"kiosk\"")
        XCTAssertEqual(try encode(ChatRunState.unknown("paused")), "\"paused\"")
        XCTAssertEqual(try encode(ApprovalStatus.unknown("suspended")), "\"suspended\"")
        XCTAssertEqual(
            try encode(ApprovalResolution.unknown("pending")), "\"pending\""
        )
        XCTAssertEqual(
            try encode(ConversationTitleKind.unknown("future")), "\"future\""
        )
        XCTAssertEqual(try encode(EngineMessageKind.unknown("digest")), "\"digest\"")
        XCTAssertEqual(try encode(DeviceKind.unknown("kiosk")), "\"kiosk\"")
        XCTAssertEqual(
            try encode(PermissionState.unknown("future_grant")), "\"future_grant\""
        )
        XCTAssertEqual(try encode(ActivityKind.unknown("memory")), "\"memory\"")
        XCTAssertEqual(try encode(ActivityState.unknown("running")), "\"running\"")
        XCTAssertEqual(
            try encode(ActivityActionKind.unknown("teleport")), "\"teleport\""
        )
        XCTAssertEqual(try encode(ApprovalIcon.unknown("sparkles")), "\"sparkles\"")
        XCTAssertEqual(try encode(ApprovalTitleKey.unknown("future")), "\"future\"")
    }

    func testARequestCarryingAnUnknownValueSendsTheOriginalRawValue() throws {
        let spec = GoalSpec(
            title: "Learn", category: "Learning",
            status: .unknown("paused"), progressNote: ""
        )
        XCTAssertTrue(try encode(spec).contains("\"status\":\"paused\""))
        XCTAssertFalse(try encode(spec).contains("\"unknown\""))
        let patch = GoalPatch(
            title: nil, category: nil, status: .unknown("paused"), progressNote: nil
        )
        XCTAssertTrue(try encode(patch).contains("\"status\":\"paused\""))
        let schedule = ScheduleSpec(
            goalID: nil, prompt: "Check the inbox", kind: .unknown("yearly"),
            cron: nil, runAt: nil, timezone: "Europe/Istanbul", needsDesktop: false,
            approvalMode: .unknown("sometimes"), provider: .unknown("other"),
            enabled: true
        )
        let wire = try encode(schedule)
        XCTAssertTrue(wire.contains("\"kind\":\"yearly\""))
        XCTAssertTrue(wire.contains("\"approval_mode\":\"sometimes\""))
        XCTAssertTrue(wire.contains("\"provider\":\"other\""))
        XCTAssertFalse(wire.contains("\"unknown\""))
    }

    // MARK: - Neutral fallbacks

    func testUnknownValuesReadNeutrally() throws {
        let unknown = String(localized: "Unknown", table: "Shared", bundle: .module)
        let approval = Approval(
            id: "a1", runID: "r1", tool: "browser_navigate",
            category: .webBrowsing, categories: [.webBrowsing], summary: "Open",
            status: .unknown("suspended"), createdAt: "2026-12-10T03:30:15Z",
            decidedAt: nil, decidedByDevice: nil
        )
        let presentation = approvalRowPresentation(for: approval)
        XCTAssertEqual(presentation.statusText, unknown)
        XCTAssertEqual(presentation.statusColor, .textSecondary)

        XCTAssertEqual(feedStatusTint(.unknown("skipped")), .textSecondary)
        XCTAssertEqual(
            activityRowStyle(for: .unknown("memory")),
            ActivityRowStyle(icon: .chat, tint: .textPrimary, fill: .surfaceMuted, fillOpacity: 1)
        )
        let idea = Idea(
            id: "idea-1", title: "Sort", why: "Growing.", kind: .unknown("goal"),
            prompt: "Sort them", cron: nil, createdAt: Date(timeIntervalSince1970: 0)
        )
        XCTAssertEqual(ideaRowModel(idea).icon, .more)
        XCTAssertEqual(ideaRowModel(idea).tint, .textSecondary)
        let status = permissionStatusPresentation(for: .unknown("future_grant"))
        XCTAssertEqual(status.text, unknown)
        XCTAssertNil(status.dot)
        XCTAssertEqual(scheduleProviderName("other"), "other")
        XCTAssertEqual(scheduleGlyph(try schedule(kind: .unknown("yearly"))), .clockThree)
        XCTAssertNil(liveActionText(for: .unknown("teleport"), host: nil, locale: Locale(identifier: "en_US")))
        XCTAssertEqual(
            activityActionText(for: .unknown("teleport"), locale: Locale(identifier: "en_US")),
            String(localized: LocalizedStringResource("Unknown", table: "Shared", locale: Locale(identifier: "en_US"), bundle: .module))
        )
        XCTAssertNil(conversationApprovalMode(conversation(mode: "sometimes")))
    }

    func testAnUnknownFeedRowShowsItsOwnTitleAndSummary() throws {
        let item = FeedItem(
            id: "run-1", scheduleID: "s1", title: "Morning brief",
            titleKind: .unknown("named"), summary: "Engine text",
            status: .unknown("skipped"),
            finishedAt: try isoDate("2026-12-10T07:00:00+00:00"), conversationID: "chat-1"
        )
        XCTAssertEqual(
            feedTitleText(for: item, locale: Locale(identifier: "en_US")), "Morning brief"
        )
        XCTAssertEqual(
            feedSummaryText(for: item, locale: Locale(identifier: "en_US")), "Engine text"
        )
    }

    func testAnUnknownActivityTitleKindShowsTheRowTitle() {
        let item = ActivityItem(
            id: "r1", conversationID: "c1", kind: .chat, title: "Book the flight",
            titleKind: .unknown("named"), detail: "Done", icon: .chat,
            time: Date(timeIntervalSince1970: 0), approvalID: nil,
            state: .finished, approvalSummary: nil
        )
        XCTAssertEqual(
            activityTitleText(for: item, locale: Locale(identifier: "en_US")),
            "Book the flight"
        )
    }

    func testAnUnknownGoalStatusStaysVisibleAndKeepsItsValueOnEdit() {
        let goal = Goal(
            id: "g1", title: "Learn", category: "Learning",
            status: .unknown("paused"), progressNote: "",
            createdAt: "2026-12-10T03:30:15Z"
        )
        let sections = goalSections([goal])
        XCTAssertEqual(sections.count, 2)
        XCTAssertEqual(sections[1].goals, [goal])
        XCTAssertEqual(
            editedGoalStatus(current: .unknown("paused"), tracking: false),
            .unknown("paused")
        )
    }

    func testAnUnknownOriginFallsBackToANewChat() throws {
        let conversation = ConversationOut(
            id: "c1", title: nil, createdAt: "2026-12-10T00:00:00Z",
            displayTitle: nil, lastMessageAt: nil, preview: nil,
            approvalMode: nil, origin: .unknown("kiosk"), titleKind: .literal
        )
        XCTAssertEqual(
            drawerSideChat(from: conversation, locale: Locale(identifier: "en_US")).title,
            "New chat"
        )
    }

    // MARK: - Helpers

    private func schedule(kind: ScheduleKind) throws -> Schedule {
        Schedule(
            id: "s1", goalID: nil, prompt: "Check", kind: kind, cron: nil,
            runAt: nil, timezone: "Europe/Istanbul", needsDesktop: false,
            approvalMode: .askRisky, provider: .claudeSubscription, enabled: true,
            lastSlot: nil, createdAt: "2026-12-10T03:30:15Z", blocked: nil
        )
    }

    private func conversation(mode: String?) -> ConversationOut {
        ConversationOut(
            id: "c1", title: nil, createdAt: "2026-12-10T00:00:00Z",
            displayTitle: nil, lastMessageAt: nil, preview: nil,
            approvalMode: mode, origin: .chat, titleKind: .literal
        )
    }
}
