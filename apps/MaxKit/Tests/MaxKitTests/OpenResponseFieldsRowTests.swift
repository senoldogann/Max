import XCTest
@testable import MaxKit

/// Task 593: row checks for the fields the five gate-red PRs add
/// values to, split from OpenResponseFieldsTests so each file stays
/// under the line limit. Each helper decodes the listed route's own
/// model with an unknown value in the listed field.
extension OpenResponseFieldsTests {

    /// One approval_requested run event with `field` unknown; the
    /// event itself is the row the stream decodes.
    func approvalRequestedRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "type": "approval_requested",
            "approval_id": "approval-1",
            "category": "send",
            "categories": ["send"],
            "summary": "Send a file",
            "title_key": "generic",
            "icon": "generic",
        ]
        if field == "categories" {
            row[field] = ["a_value_from_the_future"]
        } else {
            row[field] = "a_value_from_the_future"
        }
        let data = try JSONSerialization.data(withJSONObject: row)
        let decoded = try JSONDecoder().decode(RunEvent.self, from: data)
        guard case .approvalRequested(let event) = decoded else { return false }
        switch field {
        case "category": return event.category.isUnknown
        case "categories": return event.categories.first?.isUnknown == true
        case "title_key": return event.titleKey?.isUnknown == true
        case "icon": return event.icon?.isUnknown == true
        default: return false
        }
    }

    /// The policy routes answer the whole policy; an unknown category
    /// id keeps its raw value and its row.
    func policyRow() throws -> Bool {
        let decoded = try JSONDecoder().decode(
            PermissionPolicy.self,
            from: Data(
                """
                {"revision":1,"categories":[{"id":"a_value_from_the_future",\
                "choice":"ask","effective":{"ask_risky":"ask","full_auto":"allow"}}]}
                """.utf8
            )
        )
        let category = decoded.categories.first
        return decoded.categories.count == 1
            && category?.id.isUnknown == true
            && category?.id.rawValue == "a_value_from_the_future"
    }

    /// One error run event: an unknown code, or an unknown detail
    /// kind beside a known code.
    func errorEventRow(_ field: String) throws -> Bool {
        var row: [String: Any] = [
            "type": "error",
            "code": "transient",
            "message": "It failed",
            "error_detail": ["kind": "transient"],
        ]
        if field == "code" {
            row[field] = "a_value_from_the_future"
        } else {
            row["error_detail"] = ["kind": "a_value_from_the_future"]
        }
        let data = try JSONSerialization.data(withJSONObject: row)
        let decoded = try JSONDecoder().decode(RunEvent.self, from: data)
        guard case .error(let code, _, let detail) = decoded else { return false }
        switch field {
        case "code": return code.isUnknown && code.rawValue == "a_value_from_the_future"
        case "error_detail": return detail?.kind == "a_value_from_the_future"
        default: return false
        }
    }

    /// One message row whose failure carries the unknown field.
    func messageFailureRow(_ field: String) throws -> Bool {
        var failure: [String: Any] = [
            "code": "transient",
            "message": "It failed",
            "error_detail": ["kind": "transient"],
        ]
        if field == "code" {
            failure[field] = "a_value_from_the_future"
        } else {
            failure["error_detail"] = ["kind": "a_value_from_the_future"]
        }
        let row: [String: Any] = [
            "id": "0123456789abcdef0123456789abcdef",
            "conversation_id": "home-1",
            "role": "user",
            "text": "Morning summary",
            "created_at": "2026-12-14T08:30:00Z",
            "failure": failure,
        ]
        let data = try JSONSerialization.data(withJSONObject: [row])
        let decoded = try JSONDecoder().decode([MessageOut].self, from: data)
        guard decoded.count == 1, let failure = decoded.first?.failure else { return false }
        switch field {
        case "code":
            return failure.code.isUnknown
                && failure.code.rawValue == "a_value_from_the_future"
        case "error_detail":
            return failure.errorDetail?.kind == "a_value_from_the_future"
        default: return false
        }
    }

    /// The memory routes answer one document; a file this build does
    /// not know keeps its raw value and the document reads whole.
    func memoryDocumentRow() throws -> Bool {
        let decoded = try JSONDecoder().decode(
            MemoryDocument.self,
            from: Data(
                """
                {"file":"a_value_from_the_future","content":"Notes","sha256":"abc",\
                "bytes":5,"budget_bytes":null,"updated_at":"2026-12-14T08:30:00Z"}
                """.utf8
            )
        )
        return decoded.file.isUnknown
            && decoded.file.rawValue == "a_value_from_the_future"
            && decoded.content == "Notes"
    }
}
