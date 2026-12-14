import XCTest
@testable import MaxKit

/// Task 530: the optional-response-fields list the contract gate reads
/// from this checkout. The engine marks every response field it always
/// sends as required, so a field added to a response is breaking for
/// this app against the installed engine, which does not send it,
/// unless this app decodes it as optional (a capability flag on
/// `GET /v1/version`). The list names those fields, and every entry is
/// proven here by decoding one minimal row of the listed route's own
/// model with the field absent: the row must still be there, with the
/// property nil. A listed field with no row check fails, so the list
/// cannot excuse a field the build would refuse to decode.
final class OptionalResponseFieldsTests: XCTestCase {

    private struct Entry: Decodable {
        let field: String
        let type: String
    }

    func testEveryListedFieldDecodesAsOptionalInItsRow() throws {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: "optional-response-fields", withExtension: "json")
        )
        let entries = try JSONDecoder().decode([Entry].self, from: Data(contentsOf: url))
        for entry in entries {
            let check = try XCTUnwrap(
                rowCheck(entry.field),
                "optional-response-fields.json lists \(entry.field) with no row decode check"
            )
            XCTAssertTrue(
                try check(),
                "\(entry.field) (\(entry.type)) does not decode as optional in its row"
            )
        }
    }

    func testAListedFieldWithoutARowCheckFails() {
        XCTAssertNil(rowCheck("GET /v1/version response 200.a_field_from_the_future"))
    }

    /// The row check for a listed field, or nil when there is none. Each
    /// check decodes one row of the route's own model without the field
    /// and returns whether the row survived with the property nil. Add a
    /// case with each entry, for example:
    ///
    ///     case "GET /v1/version response 200.some_flag":
    ///         return {
    ///             let json = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":true}"#
    ///             let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
    ///             return row.someFlag == nil
    ///         }
    private func rowCheck(_ field: String) -> (() throws -> Bool)? {
        switch field {
        default:
            return nil
        }
    }
}
