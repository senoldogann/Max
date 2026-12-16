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

    /// One memory change whose actor and op both come from a newer engine;
    /// the page and the known row beside it must stay readable.
    private func memoryChangesRow() throws -> MemoryChange {
        let page = try JSONDecoder().decode(
            MemoryChangesPage.self,
            from: Data(
                """
                {"changes":[
                  {"id":2,"actor":"a_value_from_the_future","op":"a_value_from_the_future",
                   "created_at":"2026-12-15T10:00:00+00:00"},
                  {"id":1,"actor":"owner","op":"owner_save",
                   "created_at":"2026-12-15T09:00:00+00:00"}],
                 "next_before":null}
                """.utf8
            )
        )
        XCTAssertEqual(page.changes.count, 2)
        return try XCTUnwrap(page.changes.first)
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
        } else if field == "refusal_reason" || field == "refusal_title_key" {
            var refusal: [String: Any] = [
                "reason": "blocked_by_policy",
                "title_key": "generic",
                "title_args": [String: Any](),
            ]
            refusal[field == "refusal_reason" ? "reason" : "title_key"] =
                "a_value_from_the_future"
            row["refusal"] = refusal
        } else if field == "error_detail" {
            row[field] = ["kind": "a_value_from_the_future"]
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
        case "error_detail": return item.errorDetail?.kind == "a_value_from_the_future"
        case "refusal_reason": return item.refusal?.reason.isUnknown == true
        case "refusal_title_key": return item.refusal?.titleKey.isUnknown == true
        default: return false
        }
    }

    private func approvalRow(_ field: String) throws -> Bool {
        let data = try JSONSerialization.data(withJSONObject: [approvalObject(field)])
        let decoded = try JSONDecoder().decode([Approval].self, from: data)
        guard decoded.count == 1, let approval = decoded.first else { return false }
        return approvalFieldIsUnknown(approval, field)
    }

    /// The decision route answers one approval object, not a list;
    /// the same fields must read openly there.
    private func approvalDecisionRow(_ field: String) throws -> Bool {
        let data = try JSONSerialization.data(withJSONObject: approvalObject(field))
        let approval = try JSONDecoder().decode(Approval.self, from: data)
        return approvalFieldIsUnknown(approval, field)
    }

    private func approvalObject(_ field: String) -> [String: Any] {
        var row: [String: Any] = [
            "id": "approval-1",
            "run_id": "run-1",
            "tool": "browser_upload",
            "category": "send",
            "categories": ["send"],
            "summary": "Send a file",
            "status": "pending",
            "created_at": "2026-12-12T10:00:00+00:00",
            "title_key": "generic",
            "icon": "generic",
        ]
        switch field {
        case "categories":
            row[field] = ["a_value_from_the_future"]
        default:
            row[field] = "a_value_from_the_future"
        }
        return row
    }

    private func approvalFieldIsUnknown(_ approval: Approval, _ field: String) -> Bool {
        switch field {
        case "status": return approval.status.isUnknown
        case "category": return approval.category.isUnknown
        case "categories": return approval.categories.first?.isUnknown == true
        case "title_key": return approval.titleKey?.isUnknown == true
        case "icon": return approval.icon?.isUnknown == true
        default: return false
        }
    }

    /// One tool step event with `field` set to an unknown value; the
    /// other fields hold known values, so only the listed field is
    /// from the future. The row is the run event itself: a step whose
    /// kind, outcome or reason this build does not know must still
    /// decode, with the field read openly.
    private func toolStepRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "type": "tool_step",
            "call_id": "call-1",
            "agent": 0,
            "depth": 0,
            "kind": "page_open",
            "tool": "browser_navigate",
            "target": "example.com",
            "outcome": "denied",
            "reason": "owner_denied",
            "counts": [String: Any](),
            "started_at": "2026-12-14T00:00:00+00:00",
            "duration_ms": 12,
        ]
        row[field] = "a_value_from_the_future"
        let data = try JSONSerialization.data(withJSONObject: row)
        let decoded = try JSONDecoder().decode(RunEvent.self, from: data)
        guard case .toolStep(let step) = decoded else { return false }
        switch field {
        case "kind": return step.kind.isUnknown
        case "outcome": return step.outcome.isUnknown
        case "reason": return step.reason?.isUnknown == true
        default: return false
        }
    }

    /// One step refused event with `field` set to an unknown value;
    /// the other fields hold known values, so only the listed field
    /// is from the future. The row is the run event itself: a refusal
    /// whose reason, category or title kind this build does not know
    /// must still decode, with the field read openly.
    private func stepRefusedRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "type": "step_refused",
            "tool": "browser_act",
            "reason": "blocked_by_policy",
            "categories": ["payment"],
            "title_key": "generic",
            "title_args": [String: Any](),
        ]
        if field == "categories" {
            row[field] = ["a_value_from_the_future"]
        } else {
            row[field] = "a_value_from_the_future"
        }
        let data = try JSONSerialization.data(withJSONObject: row)
        let decoded = try JSONDecoder().decode(RunEvent.self, from: data)
        guard case .stepRefused(let event) = decoded else { return false }
        switch field {
        case "reason": return event.refusal.reason.isUnknown
        case "categories": return event.refusal.categories.first?.isUnknown == true
        case "title_key": return event.refusal.titleKey.isUnknown
        default: return false
        }
    }

    /// One grouped run step with `field` set to an unknown value
    /// (task 539): the group and step must still decode openly.
    private func runStepsRow(_ field: String) throws -> Bool {
        var step: [String: Any] = [
            "call_id": "call-1",
            "agent": 1,
            "depth": 1,
            "kind": "web_search",
            "tool": "web_search",
            "outcome": "unknown",
            "reason": "tool_error",
            "counts": [String: Any](),
            "started_at": "2026-12-14T00:00:00+00:00",
        ]
        step[field] = "a_value_from_the_future"
        let row: [String: Any] = [
            "run_id": "run-1",
            "groups": [["agent": 1, "steps": [step]]],
        ]
        let data = try JSONSerialization.data(withJSONObject: row)
        let decoded = try JSONDecoder().decode(RunSteps.self, from: data)
        guard let decodedStep = decoded.groups.first?.steps.first else { return false }
        switch field {
        case "kind": return decodedStep.kind.isUnknown
        case "outcome": return decodedStep.outcome.isUnknown
        case "reason": return decodedStep.reason?.isUnknown == true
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
        case "GET /v1/approvals response 200[].category":
            return try approvalRow("category")
        case "GET /v1/approvals response 200[].title_key":
            return try approvalRow("title_key")
        case "GET /v1/approvals response 200[].icon":
            return try approvalRow("icon")
        case "POST /v1/approvals/{approval_id}/decision response 200.category":
            return try approvalDecisionRow("category")
        case "POST /v1/approvals/{approval_id}/decision response 200.categories[]":
            return try approvalDecisionRow("categories")
        case "POST /v1/approvals/{approval_id}/decision response 200.title_key":
            return try approvalDecisionRow("title_key")
        case "POST /v1/approvals/{approval_id}/decision response 200.icon":
            return try approvalDecisionRow("icon")
        case "GET /v1/policy response 200.categories[].id":
            return try policyRow()
        case "PATCH /v1/policy/categories/{category_id} response 200.categories[].id":
            return try policyRow()
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.category":
            return try approvalRequestedRow("category")
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.categories[]":
            return try approvalRequestedRow("categories")
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.title_key":
            return try approvalRequestedRow("title_key")
        case "GET /v1/runs/{run_id}/events response 200<approval_requested>.icon":
            return try approvalRequestedRow("icon")
        case "GET /v1/activity response 200[].error_detail.kind":
            return try activityRow("error_detail")
        case "GET /v1/conversations/{conversation_id}/messages response 200[].failure.code":
            return try messageFailureRow("code")
        case "GET /v1/conversations/{conversation_id}/messages response 200[].failure.error_detail.kind":
            return try messageFailureRow("error_detail")
        case "GET /v1/feed response 200[].error_detail.kind":
            let decoded = try rows(
                FeedItem.self,
                """
                [{"id":"feed-1","schedule_id":"schedule-1","title":"Morning summary",\
                "title_kind":"prompt","summary":"It failed","status":"failed",\
                "finished_at":"2026-12-14T08:30:00Z","conversation_id":"home-1",\
                "error_detail":{"kind":"a_value_from_the_future"}}]
                """
            )
            return decoded.count == 1
                && decoded.first?.errorDetail?.kind == "a_value_from_the_future"
        case "GET /v1/runs/{run_id}/events response 200<error>.code":
            return try errorEventRow("code")
        case "GET /v1/runs/{run_id}/events response 200<error>.error_detail.kind":
            return try errorEventRow("error_detail")
        case "GET /v1/memory/{file} response 200.file":
            return try memoryDocumentRow()
        case "PUT /v1/memory/{file} response 200.file":
            return try memoryDocumentRow()
        case "GET /v1/memory-changes response 200.changes[].actor":
            return try memoryChangesRow().actor.isUnknown
        case "GET /v1/memory-changes response 200.changes[].op":
            return try memoryChangesRow().op.isUnknown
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
        case "GET /v1/runs/{run_id}/events response 200<tool_step>.kind":
            return try toolStepRow("kind")
        case "GET /v1/runs/{run_id}/events response 200<tool_step>.outcome":
            return try toolStepRow("outcome")
        case "GET /v1/runs/{run_id}/events response 200<tool_step>.reason":
            return try toolStepRow("reason")
        case "GET /v1/runs/{run_id}/events response 200<step_refused>.reason":
            return try stepRefusedRow("reason")
        case "GET /v1/runs/{run_id}/events response 200<step_refused>.categories[]":
            return try stepRefusedRow("categories")
        case "GET /v1/runs/{run_id}/events response 200<step_refused>.title_key":
            return try stepRefusedRow("title_key")
        case "GET /v1/activity response 200[].refusal.reason":
            return try activityRow("refusal_reason")
        case "GET /v1/activity response 200[].refusal.title_key":
            return try activityRow("refusal_title_key")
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
        case "GET /v1/conversations/{conversation_id}/messages response 200[].attachments[].kind":
            // The row is the message; its attachment carries the
            // unknown kind, and both must still be there.
            let decoded = try rows(
                MessageOut.self,
                """
                [{"id":"0123456789abcdef0123456789abcdef","conversation_id":"home-1",
                  "role":"user","text":"Here is the file",
                  "created_at":"2026-12-14T08:30:00Z","failure":null,
                  "attachments":[{"id":"attachment-1",
                    "kind":"a_value_from_the_future","name":"notes.bin",
                    "byte_size":12,"width":null,"height":null}]}]
                """
            )
            return decoded.count == 1
                && decoded.first?.attachments.first?.kind.isUnknown == true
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
        case "POST /v1/schedules/{schedule_id}/run response 202.state":
            // A newer engine's state word stays readable, so Run now can
            // word it or pass it through.
            let decoded = try JSONDecoder().decode(
                ScheduleRunStart.self,
                from: Data(
                    """
                    {"run_id":null,"conversation_id":null,"schedule_id":"schedule-1",\
                    "state":"a_value_from_the_future"}
                    """.utf8
                )
            )
            return decoded.state == "a_value_from_the_future"
        case "GET /v1/schedules/{schedule_id}/runs response 200[].status":
            let decoded = try rows(
                ScheduleRun.self,
                """
                [{"id":"run-1","status":"a_value_from_the_future",\
                  "created_at":"2026-01-01T00:00:00+00:00","finished_at":null}]
                """
            )
            return decoded.count == 1 && decoded.first?.status == "a_value_from_the_future"
        case "GET /v1/runs/{run_id}/steps response 200.groups[].steps[].kind":
            return try runStepsRow("kind")
        case "GET /v1/runs/{run_id}/steps response 200.groups[].steps[].outcome":
            return try runStepsRow("outcome")
        case "GET /v1/runs/{run_id}/steps response 200.groups[].steps[].reason":
            return try runStepsRow("reason")
        case "GET /v1/version response 200.features[]":
            // This route answers one object, so the object is its own row: an
            // unknown feature name from a newer engine must leave the list
            // readable, and the known name beside it still counts.
            let decoded = try JSONDecoder().decode(
                VersionOut.self,
                from: Data(
                    """
                    {"api_version":3,"engine_version":"0.1.0","chat_queue":true,\
                    "features":["message_edit","live_remote_input","a_value_from_the_future"]}
                    """.utf8
                )
            )
            return decoded.supports(.messageEdit)
                && decoded.supports(.liveRemoteInput)
                && decoded.features?.contains("a_value_from_the_future") == true
                // The typed reading skips the name this build does not know.
                && decoded.engineFeatures == Set([EngineFeature.messageEdit, .liveRemoteInput])
        default:
            XCTFail("open-response-fields.json lists \(field) with no row decode check")
            return false
        }
    }
}
