import Foundation
import XCTest
@testable import MaxKit

/// Task 865 slice 4: office_file items into the chat's office file cards.
final class OfficeFileCardTests: XCTestCase {

    func testTheWireKeysDecode() throws {
        let json = #"{"id":"c","type":"office_file","fallback":"f","name":"Book.xlsx","#
            + #""format":"xlsx","action":"appended","summary":"2 sheets","size_bytes":2048,"#
            + #""path":"~/Book.xlsx"}"#
        let decoded = try JSONDecoder().decode(MessageItemOut.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.name, "Book.xlsx")
        XCTAssertEqual(decoded.format, "xlsx")
        XCTAssertEqual(decoded.action, "appended")
        XCTAssertEqual(decoded.sizeBytes, 2048)
        XCTAssertEqual(decoded.path, "~/Book.xlsx")
    }
}
