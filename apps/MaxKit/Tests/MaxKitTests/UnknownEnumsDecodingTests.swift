import Foundation
import XCTest
@testable import MaxKit

/// Every enum the engine may grow decodes an unknown raw value into
/// `.unknown` instead of failing the response that carries it.
final class UnknownEnumsDecodingTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, from json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    // MARK: - Each open enum decodes an unknown value

    func testEachOpenEnumDecodesAnUnknownValue() throws {
        XCTAssertEqual(ConversationOrigin(rawValue: "kiosk"), .unknown("kiosk"))
        XCTAssertEqual(ChatRunState(rawValue: "paused"), .unknown("paused"))
        XCTAssertEqual(ApprovalResolution(rawValue: "pending"), .unknown("pending"))
        XCTAssertEqual(ApprovalStatus(rawValue: "suspended"), .unknown("suspended"))
        XCTAssertEqual(ConversationTitleKind(rawValue: "future"), .unknown("future"))
        XCTAssertEqual(EngineMessageKind(rawValue: "digest"), .unknown("digest"))
        XCTAssertEqual(ActiveRun.Status(rawValue: "paused"), .unknown("paused"))
        XCTAssertEqual(FeedStatus(rawValue: "skipped"), .unknown("skipped"))
        XCTAssertEqual(FeedTitleKind(rawValue: "named"), .unknown("named"))
        XCTAssertEqual(IdeaKind(rawValue: "goal"), .unknown("goal"))
        XCTAssertEqual(GoalStatus(rawValue: "paused"), .unknown("paused"))
        XCTAssertEqual(ScheduleKind(rawValue: "yearly"), .unknown("yearly"))
        XCTAssertEqual(ApprovalMode(rawValue: "sometimes"), .unknown("sometimes"))
        XCTAssertEqual(ProviderName(rawValue: "other"), .unknown("other"))
        XCTAssertEqual(DeviceKind(rawValue: "kiosk"), .unknown("kiosk"))
        XCTAssertEqual(PermissionState(rawValue: "future_grant"), .unknown("future_grant"))
        XCTAssertEqual(ActivityKind(rawValue: "memory"), .unknown("memory"))
        XCTAssertEqual(ActivityIcon(rawValue: "sparkles"), .unknown("sparkles"))
        XCTAssertEqual(ActivityState(rawValue: "paused"), .unknown("paused"))
        XCTAssertEqual(ActivityTitleKind(rawValue: "named"), .unknown("named"))
        XCTAssertEqual(ActivityActionKind(rawValue: "teleport"), .unknown("teleport"))
        XCTAssertEqual(ApprovalIcon(rawValue: "sparkles"), .unknown("sparkles"))
        XCTAssertEqual(ApprovalTitleKey(rawValue: "future"), .unknown("future"))
    }

    func testEachOpenEnumDecodesAnUnknownValueFromTheWire() throws {
        XCTAssertEqual(
            try decode(ConversationOrigin.self, from: "\"kiosk\""), .unknown("kiosk")
        )
        XCTAssertEqual(
            try decode(ChatRunState.self, from: "\"paused\""), .unknown("paused")
        )
        XCTAssertEqual(
            try decode(ApprovalResolution.self, from: "\"pending\""), .unknown("pending")
        )
        XCTAssertEqual(
            try decode(ApprovalStatus.self, from: "\"suspended\""), .unknown("suspended")
        )
        XCTAssertEqual(
            try decode(ConversationTitleKind.self, from: "\"future\""), .unknown("future")
        )
        XCTAssertEqual(
            try decode(EngineMessageKind.self, from: "\"digest\""), .unknown("digest")
        )
        XCTAssertEqual(
            try decode(FeedStatus.self, from: "\"skipped\""), .unknown("skipped")
        )
        XCTAssertEqual(
            try decode(FeedTitleKind.self, from: "\"named\""), .unknown("named")
        )
        XCTAssertEqual(try decode(IdeaKind.self, from: "\"goal\""), .unknown("goal"))
        XCTAssertEqual(
            try decode(GoalStatus.self, from: "\"paused\""), .unknown("paused")
        )
        XCTAssertEqual(
            try decode(ScheduleKind.self, from: "\"yearly\""), .unknown("yearly")
        )
    }

    func testTheRestOfTheOpenEnumsDecodeAnUnknownValueFromTheWire() throws {
        XCTAssertEqual(
            try decode(ApprovalMode.self, from: "\"sometimes\""), .unknown("sometimes")
        )
        XCTAssertEqual(
            try decode(ProviderName.self, from: "\"other\""), .unknown("other")
        )
        XCTAssertEqual(
            try decode(DeviceKind.self, from: "\"kiosk\""), .unknown("kiosk")
        )
        XCTAssertEqual(
            try decode(PermissionState.self, from: "\"future_grant\""), .unknown("future_grant")
        )
        XCTAssertEqual(
            try decode(ActivityKind.self, from: "\"memory\""), .unknown("memory")
        )
        XCTAssertEqual(
            try decode(ActivityIcon.self, from: "\"sparkles\""), .unknown("sparkles")
        )
        XCTAssertEqual(
            try decode(ActivityState.self, from: "\"paused\""), .unknown("paused")
        )
        XCTAssertEqual(
            try decode(ActivityTitleKind.self, from: "\"named\""), .unknown("named")
        )
        XCTAssertEqual(
            try decode(ActivityActionKind.self, from: "\"teleport\""), .unknown("teleport")
        )
        XCTAssertEqual(
            try decode(ApprovalIcon.self, from: "\"sparkles\""), .unknown("sparkles")
        )
        XCTAssertEqual(
            try decode(ApprovalTitleKey.self, from: "\"future\""), .unknown("future")
        )
    }

    // MARK: - A response containing one still decodes

    func testAConversationWithUnknownOriginAndKindsStillDecodes() throws {
        let conversation = try decode(
            ConversationOut.self,
            from: """
                {"id":"c1","created_at":"2026-12-10T00:00:00Z","origin":"kiosk",
                 "title_kind":"future","preview_kind":"digest","title":"Hello"}
                """
        )
        XCTAssertEqual(conversation.origin, .unknown("kiosk"))
        XCTAssertEqual(conversation.titleKind, .unknown("future"))
        XCTAssertEqual(conversation.previewKind, .unknown("digest"))
    }

    func testAMessageWithUnknownRunStateAndTextKindStillDecodes() throws {
        let message = try decode(
            MessageOut.self,
            from: """
                {"id":"m1","conversation_id":"c1","role":"assistant","text":"Hi",
                 "created_at":"2026-12-10T00:00:00Z","run_state":"paused",
                 "text_kind":"digest"}
                """
        )
        XCTAssertEqual(message.runState, .unknown("paused"))
        XCTAssertEqual(message.textKind, .unknown("digest"))
    }

    func testAFeedRowWithUnknownStatusAndTitleKindStillDecodes() throws {
        let items = try decode(
            [FeedItem].self,
            from: """
                [{"id":"run-1","schedule_id":"s1","title":"Morning brief",
                  "title_kind":"named","summary":"Engine text","status":"skipped",
                  "finished_at":"2026-12-10T07:00:00+00:00","conversation_id":"chat-1"}]
                """
        )
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.status, .unknown("skipped"))
        XCTAssertEqual(item.titleKind, .unknown("named"))
    }

    func testAnIdeaWithAnUnknownKindStillDecodes() throws {
        let ideas = try decode(
            [Idea].self,
            from: """
                [{"id":"idea-1","title":"Sort the receipts","why":"It is growing.",
                  "kind":"goal","prompt":"Sort them","cron":null,
                  "created_at":"2026-12-10T07:00:00+00:00"}]
                """
        )
        XCTAssertEqual(try XCTUnwrap(ideas.first).kind, .unknown("goal"))
    }

    func testAGoalAndScheduleWithUnknownValuesStillDecode() throws {
        let goal = try decode(
            Goal.self,
            from: """
                {"id":"g1","title":"Learn","category":"Learning","status":"paused",
                 "progress_note":"","created_at":"2026-12-10T03:30:15Z"}
                """
        )
        XCTAssertEqual(goal.status, .unknown("paused"))
        let schedule = try decode(
            Schedule.self,
            from: """
                {"id":"s1","goal_id":null,"prompt":"Check the inbox","kind":"yearly",
                 "cron":null,"run_at":null,"timezone":"Europe/Istanbul",
                 "needs_desktop":false,"approval_mode":"sometimes",
                 "provider":"other","enabled":true,"last_slot":null,
                 "created_at":"2026-12-10T03:30:15Z"}
                """
        )
        XCTAssertEqual(schedule.kind, .unknown("yearly"))
        XCTAssertEqual(schedule.approvalMode, .unknown("sometimes"))
        XCTAssertEqual(schedule.provider, .unknown("other"))
    }

    func testAnApprovalWithUnknownStatusAndCategoryStillDecodes() throws {
        let approvals = try decode(
            [Approval].self,
            from: """
                [{"id":"a1","run_id":"r1","tool":"browser_navigate","category":"teleport",
                  "categories":["teleport"],"summary":"Open the site","status":"suspended",
                  "created_at":"2026-12-10T03:30:15Z"}]
                """
        )
        let approval = try XCTUnwrap(approvals.first)
        XCTAssertEqual(approval.category, .unknown(raw: "teleport"))
        XCTAssertEqual(approval.categories, [.unknown(raw: "teleport")])
        XCTAssertEqual(approval.status, .unknown("suspended"))
    }

    func testARunEventWithAnUnknownResolutionStillDecodes() throws {
        let event = try decode(
            RunEvent.self,
            from: #"{"type":"approval_resolved","approval_id":"a1","status":"pending"}"#
        )
        XCTAssertEqual(event, .approvalResolved(id: "a1", status: .unknown("pending")))
    }

    func testAnActivityRowWithUnknownValuesStillDecodes() throws {
        let items = try decode(
            [ActivityItem].self,
            from: """
                [{"id":"7bb8202cb28c467f8fecab7b3c0eed37",
                  "conversation_id":"bf38a1a31b234dbdac5a616ebfc84ab0",
                  "kind":"memory","title":"Book the flight","title_kind":"named",
                  "detail":"Done","actions":["teleport"],"icon":"sparkles",
                  "state":"paused","approval_summary":null,
                  "time":"2026-12-10T04:02:37.002134+00:00"}]
                """
        )
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.kind, .unknown("memory"))
        XCTAssertEqual(item.icon, .unknown("sparkles"))
        XCTAssertEqual(item.state, .unknown("paused"))
        XCTAssertEqual(item.titleKind, .unknown("named"))
        XCTAssertEqual(item.actions, [.unknown("teleport")])
    }

    func testADeviceWithAnUnknownKindStillDecodes() throws {
        let devices = try decode(
            [Device].self,
            from: """
                [{"id":1,"name":"Kiosk","kind":"kiosk",
                  "created_at":"2026-12-10T00:00:00Z","last_seen_at":null,"current":false}]
                """
        )
        XCTAssertEqual(try XCTUnwrap(devices.first).kind, .unknown("kiosk"))
    }

    func testPermissionsWithAnUnknownStateStillDecode() throws {
        let permissions = try decode(
            Permissions.self,
            from: """
                {"accessibility":"granted","screen_recording":"future_grant","automation":[]}
                """
        )
        XCTAssertEqual(permissions.screenRecording, .unknown("future_grant"))
    }

    func testAnActiveRunWithAnUnknownStatusStillDecodes() throws {
        let runs = try decode(
            [ActiveRun].self,
            from: """
                [{"id":"r1","conversation_id":"c1","created_at":"2026-12-10T00:00:00Z",
                  "status":"paused"}]
                """
        )
        XCTAssertEqual(try XCTUnwrap(runs.first).status, .unknown("paused"))
    }
}
