import XCTest
@testable import MaxKit

/// Task 365: the open-response-fields list the contract gate reads
/// from the stable tag. Every listed field is proven here, in the
/// build that will be tagged, by decoding one minimal row of the
/// listed route's own model with an unknown value in the listed
/// field: the row must still be there, with the field read openly.
/// Decoding the bare type would not prove the row survives its
/// containing decoder (review item 14). A listed field with no row
/// check below fails, so the list cannot claim tolerance the build
/// does not have.
final class OpenResponseFieldsTests: XCTestCase {

    private struct Entry: Decodable {
        let field: String
        let type: String
    }

    func testEveryListedFieldDecodesAnUnknownValueInItsRow() throws {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: "open-response-fields", withExtension: "json")
        )
        let entries = try JSONDecoder().decode([Entry].self, from: Data(contentsOf: url))
        XCTAssertFalse(entries.isEmpty)
        for entry in entries {
            let decoded = try decodeRowWithUnknown(entry.field)
            XCTAssertTrue(
                decoded,
                "\(entry.field) (\(entry.type)) does not decode an unknown value openly in its row"
            )
        }
    }

    private func rows<T: Decodable>(_ type: T.Type, _ json: String) throws -> [T] {
        try JSONDecoder().decode([T].self, from: Data(json.utf8))
    }

    /// One activity row with `field` set to an unknown value; the
    /// other fields hold known values, so only the listed field is
    /// from the future. `state` stays known except in its own case,
    /// where the unknown state is also not `waiting`, so no approval
    /// summary is owed.
    private func activityRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "id": "activity-1",
            "conversation_id": "conversation-1",
            "kind": "chat",
            "title": "Title",
            "title_kind": "prompt",
            "detail": "Detail",
            "icon": "chat",
            "time": "2026-12-12T10:00:00+00:00",
            "state": "finished",
            "engine_title_kind": "literal",
            "actions": ["browsed_web"],
        ]
        if field == "actions" {
            row[field] = ["a_value_from_the_future"]
        } else {
            row[field] = "a_value_from_the_future"
        }
        let data = try JSONSerialization.data(withJSONObject: [row])
        let decoded = try JSONDecoder().decode([ActivityItem].self, from: data)
        guard decoded.count == 1, let item = decoded.first else { return false }
        switch field {
        case "kind": return item.kind.isUnknown
        case "title_kind": return item.titleKind.isUnknown
        case "icon": return item.icon.isUnknown
        case "state": return item.state.isUnknown
        case "engine_title_kind": return item.engineTitleKind?.isUnknown == true
        case "actions": return item.actions.first?.isUnknown == true
        default: return false
        }
    }

    private func approvalRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "id": "approval-1",
            "run_id": "run-1",
            "tool": "browser_upload",
            "category": "send",
            "categories": ["send"],
            "summary": "Send a file",
            "status": "pending",
            "created_at": "2026-12-12T10:00:00+00:00",
        ]
        if field == "categories" {
            row[field] = ["a_value_from_the_future"]
        } else {
            row[field] = "a_value_from_the_future"
        }
        let data = try JSONSerialization.data(withJSONObject: [row])
        let decoded = try JSONDecoder().decode([Approval].self, from: data)
        guard decoded.count == 1, let approval = decoded.first else { return false }
        switch field {
        case "status": return approval.status.isUnknown
        case "categories": return approval.categories.first?.isUnknown == true
        default: return false
        }
    }

    /// Decode a one-row list of the listed route's model with an
    /// unknown value in the listed field; true when the row is there
    /// and the field landed in its unknown case.
    private func decodeRowWithUnknown(_ field: String) throws -> Bool {
        switch field {
        case "GET /v1/activity response 200[].kind":
            return try activityRow("kind")
        case "GET /v1/activity response 200[].title_kind":
            return try activityRow("title_kind")
        case "GET /v1/activity response 200[].icon":
            return try activityRow("icon")
        case "GET /v1/activity response 200[].state":
            return try activityRow("state")
        case "GET /v1/activity response 200[].engine_title_kind":
            return try activityRow("engine_title_kind")
        case "GET /v1/activity response 200[].actions[]":
            return try activityRow("actions")
        case "GET /v1/approvals response 200[].status":
            return try approvalRow("status")
        case "GET /v1/approvals response 200[].categories[]":
            return try approvalRow("categories")
        case "GET /v1/goals response 200[].status":
            let decoded = try rows(
                Goal.self,
                """
                [{"id":"goal-1","title":"Goal","category":"work",
                  "status":"a_value_from_the_future","progress_note":"",
                  "created_at":"2026-12-12T10:00:00+00:00"}]
                """
            )
            return decoded.count == 1 && decoded.first?.status.isUnknown == true
        case "GET /v1/ideas response 200[].kind":
            let decoded = try rows(
                Idea.self,
                """
                [{"id":"idea-1","title":"Idea","why":"Why",
                  "kind":"a_value_from_the_future","prompt":"Do it",
                  "created_at":"2026-12-12T10:00:00+00:00"}]
                """
            )
            return decoded.count == 1 && decoded.first?.kind.isUnknown == true
        case "GET /v1/runs/active response 200[].status":
            let decoded = try rows(
                ActiveRun.self,
                """
                [{"id":"run-1","conversation_id":"conversation-1",
                  "created_at":"2026-12-12T10:00:00+00:00",
                  "status":"a_value_from_the_future"}]
                """
            )
            return decoded.count == 1 && decoded.first?.status?.isUnknown == true
        case "GET /v1/activity response 200[].error_detail.kind":
            let decoded = try rows(
                ActivityItem.self,
                """
                [{"id":"r","conversation_id":"c","kind":"interrupted","title":"T",
                  "icon":"alert","title_kind":"prompt","state":"interrupted","detail":"legacy",
                  "time":"2026-12-12T10:00:00+00:00","engine_title_kind":"literal",
                  "error_code":"timed_out",
                  "error_detail":{"kind":"a_value_from_the_future"}}]
                """
            )
            return decoded.first?.errorDetail?.kind == "a_value_from_the_future"
        case "GET /v1/conversations/{conversation_id}/messages response 200[].failure.code":
            let decoded = try rows(
                MessageOut.self,
                """
                [{"id":"0123456789abcdef0123456789abcdef","conversation_id":"c","role":"user",
                  "text":"Hi","created_at":"2026-12-10T00:00:00Z",
                  "failure":{"code":"a_value_from_the_future","message":"legacy text"}}]
                """
            )
            return decoded.first?.failure?.code.rawValue == "a_value_from_the_future"
        case "GET /v1/conversations/{conversation_id}/messages response 200[].failure.error_detail.kind":
            let decoded = try rows(
                MessageOut.self,
                """
                [{"id":"0123456789abcdef0123456789abcdef","conversation_id":"c","role":"user",
                  "text":"Hi","created_at":"2026-12-10T00:00:00Z",
                  "failure":{"code":"timed_out","message":"legacy text",
                  "error_detail":{"kind":"a_value_from_the_future"}}}]
                """
            )
            return decoded.first?.failure?.errorDetail?.kind == "a_value_from_the_future"
        case "GET /v1/feed response 200[].error_detail.kind":
            let decoded = try rows(
                FeedItem.self,
                """
                [{"id":"r","schedule_id":"s","conversation_id":"c","title":"Morning",
                  "title_kind":"prompt","summary":"legacy text","finished_at":"2026-12-10T00:00:00Z",
                  "status":"failed","error_code":"timed_out",
                  "error_detail":{"kind":"a_value_from_the_future"}}]
                """
            )
            return decoded.first?.errorDetail?.kind == "a_value_from_the_future"
        case "GET /v1/runs/{run_id}/events response 200<error>.code":
            let event = try JSONDecoder().decode(
                RunEvent.self,
                from: Data(
                    #"{"type":"error","code":"a_value_from_the_future","message":"legacy"}"#.utf8
                )
            )
            guard case .error(let code, _, _) = event else { return false }
            return code.rawValue == "a_value_from_the_future"
        case "GET /v1/runs/{run_id}/events response 200<error>.error_detail.kind":
            let event = try JSONDecoder().decode(
                RunEvent.self,
                from: Data(
                    #"{"type":"error","code":"timed_out","message":"legacy","error_detail":{"kind":"a_value_from_the_future"}}"#
                        .utf8
                )
            )
            guard case .error(_, _, let detail) = event else { return false }
            return detail?.kind == "a_value_from_the_future"
        case "GET /v1/conversations/{conversation_id}/messages response 200[].kind":
            let decoded = try rows(
                MessageOut.self,
                """
                [{"id":"0123456789abcdef0123456789abcdef","conversation_id":"home-1",
                  "role":"user","text":"Morning summary",
                  "created_at":"2026-12-14T08:30:00Z","failure":null,
                  "kind":"a_value_from_the_future"}]
                """
            )
            return decoded.count == 1 && decoded.first?.kind?.isUnknown == true
        case "GET /v1/schedules response 200[].conversation_id":
            // A plain id, not an enum: the row proof is that a schedule
            // row carrying its home chat decodes whole, id included, so
            // the editor can open it. An older row without the key is
            // covered in ScheduleHomeChatTests.
            let decoded = try rows(
                Schedule.self,
                """
                [{"id":"s1","goal_id":null,"prompt":"Morning summary","kind":"cron",
                  "cron":"30 8 * * *","run_at":null,"timezone":"Europe/Helsinki",
                  "needs_desktop":false,"approval_mode":"ask_risky",
                  "provider":"claude-subscription","enabled":true,"last_slot":null,
                  "created_at":"2026-12-10T03:30:15Z","conversation_id":"home-1"}]
                """
            )
            return decoded.count == 1 && decoded.first?.conversationID == "home-1"
        case "GET /v1/version response 200.features[]":
            // This route answers one object, so the object is its own row: an
            // unknown feature name from a newer engine must leave the list
            // readable, and the known name beside it still counts.
            let decoded = try JSONDecoder().decode(
                VersionOut.self,
                from: Data(
                    """
                    {"api_version":3,"engine_version":"0.1.0","chat_queue":true,\
                    "features":["message_edit","a_value_from_the_future"]}
                    """.utf8
                )
            )
            return decoded.supports(.messageEdit)
                && decoded.features?.contains("a_value_from_the_future") == true
        default:
            XCTFail("open-response-fields.json lists \(field) with no row decode check")
            return false
        }
    }
}
