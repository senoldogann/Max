import Foundation
import XCTest
@testable import MaxKit

/// Task 865 slice 4: office_file items into the chat's office file cards.
final class OfficeFileCardTests: XCTestCase {

    private func message(text: String, items: [MessageItemOut]) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "c", count: 32),
            conversationID: "chat",
            role: "assistant",
            text: text,
            createdAt: "2026-12-16T12:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = 1
        message.items = items
        return message
    }

    private let fallback = "Created Report.docx — 4 sections (~/Documents/Report.docx)"

    private func item(
        format: String? = "docx", action: String? = "created", name: String? = "Report.docx"
    ) -> MessageItemOut {
        MessageItemOut(
            id: "call_1",
            type: "office_file",
            fallback: fallback,
            name: name,
            format: format,
            action: action,
            summary: "4 sections",
            sizeBytes: 12_288,
            path: "~/Documents/Report.docx"
        )
    }

    func testACreatedFileMapsToACardAndTheFallbackLeavesTheText() throws {
        let mapped = try chatMessage(from: message(text: "Done.\n\n\(fallback)", items: [item()]))
        XCTAssertEqual(mapped.text, "Done.")
        let card = try XCTUnwrap(mapped.officeFileCards.first)
        XCTAssertEqual(card.name, "Report.docx")
        XCTAssertEqual(card.format, .docx)
        XCTAssertEqual(card.action, .created)
        XCTAssertEqual(card.summary, "4 sections")
        XCTAssertEqual(card.sizeBytes, 12_288)
        XCTAssertEqual(card.path, "~/Documents/Report.docx")
        XCTAssertEqual(
            card.fileURL?.path,
            (NSHomeDirectory() as NSString).appendingPathComponent("Documents/Report.docx")
        )
    }

    func testAnUnknownFormatOrActionDropsToTheFallbackWords() throws {
        let mapped = try chatMessage(
            from: message(
                text: fallback,
                items: [item(format: "odt"), item(action: "deleted"), item(name: nil)]
            )
        )
        XCTAssertTrue(mapped.officeFileCards.isEmpty)
        XCTAssertEqual(mapped.text, fallback)
    }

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
