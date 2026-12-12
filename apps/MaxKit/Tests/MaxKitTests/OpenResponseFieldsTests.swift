import XCTest
@testable import MaxKit

/// Task 365: the open-response-fields list the contract gate reads
/// from the stable tag. Every listed field is proven here, in the
/// build that will be tagged, by decoding a wire value this build
/// does not know: the field must read openly, not throw. A listed
/// type with no decode check below fails, so the list cannot claim
/// tolerance the build does not have.
final class OpenResponseFieldsTests: XCTestCase {

    private struct Entry: Decodable {
        let field: String
        let type: String
    }

    func testEveryListedFieldDecodesAnUnknownValue() throws {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: "open-response-fields", withExtension: "json")
        )
        let entries = try JSONDecoder().decode([Entry].self, from: Data(contentsOf: url))
        XCTAssertFalse(entries.isEmpty)
        for entry in entries {
            let decoded = try decodeUnknown(entry.type)
            XCTAssertTrue(
                decoded,
                "\(entry.field) (\(entry.type)) does not decode an unknown value openly"
            )
        }
    }

    /// Decode `"a_value_from_the_future"` as the named type; true when
    /// it lands in the unknown case instead of throwing.
    private func decodeUnknown(_ type: String) throws -> Bool {
        let data = Data(#""a_value_from_the_future""#.utf8)
        let decoder = JSONDecoder()
        switch type {
        case "ActivityKind":
            return try decoder.decode(ActivityKind.self, from: data).isUnknown
        case "ActivityTitleKind":
            return try decoder.decode(ActivityTitleKind.self, from: data).isUnknown
        case "ActivityIcon":
            return try decoder.decode(ActivityIcon.self, from: data).isUnknown
        case "ActivityState":
            return try decoder.decode(ActivityState.self, from: data).isUnknown
        case "ConversationTitleKind":
            return try decoder.decode(ConversationTitleKind.self, from: data).isUnknown
        case "ActivityActionKind":
            return try decoder.decode(ActivityActionKind.self, from: data).isUnknown
        case "ApprovalStatus":
            return try decoder.decode(ApprovalStatus.self, from: data).isUnknown
        case "ApprovalCategory":
            return try decoder.decode(ApprovalCategory.self, from: data).isUnknown
        case "GoalStatus":
            return try decoder.decode(GoalStatus.self, from: data).isUnknown
        case "IdeaKind":
            return try decoder.decode(IdeaKind.self, from: data).isUnknown
        case "ActiveRun.Status":
            return try decoder.decode(ActiveRun.Status.self, from: data).isUnknown
        default:
            XCTFail("open-response-fields.json lists \(type) with no decode check")
            return false
        }
    }
}
