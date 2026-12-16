import Foundation
import SwiftUI
import XCTest
@testable import MaxKit

#if os(macOS)
    import AppKit
#endif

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
        format: String? = "docx", action: String? = "created", name: String? = "Report.docx",
        path: String? = "~/Documents/Report.docx",
        openPath: String? = (NSHomeDirectory() as NSString)
            .appendingPathComponent("Documents/Report.docx")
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
            path: path,
            openPath: openPath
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
            + #""path":"~/Book.xlsx","open_path":"/Users/owner/Book.xlsx"}"#
        let decoded = try JSONDecoder().decode(MessageItemOut.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.name, "Book.xlsx")
        XCTAssertEqual(decoded.format, "xlsx")
        XCTAssertEqual(decoded.action, "appended")
        XCTAssertEqual(decoded.sizeBytes, 2048)
        XCTAssertEqual(decoded.path, "~/Book.xlsx")
        XCTAssertEqual(decoded.openPath, "/Users/owner/Book.xlsx")
    }

    /// Task 889: the display path is escaped and shortened text, so a
    /// legacy card that carries only it keeps its name and action but
    /// has nothing Open, Finder or Copy path may use.
    func testALegacyCardWithoutOpenPathHasNoUsablePath() throws {
        let mapped = try chatMessage(
            from: message(
                text: fallback,
                items: [item(path: "~/Documents/Repor\\u2026.docx", openPath: nil)]
            )
        )
        let card = try XCTUnwrap(mapped.officeFileCards.first)
        XCTAssertEqual(card.name, "Report.docx")
        XCTAssertNil(card.verifiedPath)
        XCTAssertNil(card.fileURL)
    }

    /// Task 889: only the engine's exact path is used, and only when
    /// it is absolute, names this card's format and sits under an
    /// allowed root.
    func testOnlyTheVerifiedPathUnderAnAllowedRootOpens() throws {
        let home = NSHomeDirectory()
        let exact = (home as NSString).appendingPathComponent("Documents/Re port.docx")
        let mapped = try chatMessage(
            from: message(text: fallback, items: [item(openPath: exact)])
        )
        let card = try XCTUnwrap(mapped.officeFileCards.first)
        XCTAssertEqual(card.verifiedPath, exact)
        XCTAssertEqual(card.fileURL?.path, exact)

        for unusable in [
            "", "Documents/Report.docx", "/etc/Report.docx",
            (home as NSString).appendingPathComponent("Documents/Report.app"),
            (home as NSString).appendingPathComponent("Documents/Report.xlsx"),
        ] {
            let mapped = try chatMessage(
                from: message(text: fallback, items: [item(openPath: unusable)])
            )
            let card = try XCTUnwrap(mapped.officeFileCards.first)
            XCTAssertNil(card.fileURL, unusable)
        }
    }

    #if os(macOS)
        /// Task 925, from dot's review of #1086: the 56 pt row height
        /// sat on the outer row while the primary button's hit shape
        /// was its two-line label, so the row did not prove a 44 pt
        /// tap target. The button itself must measure at least 44 pt
        /// tall (its label carries the row height: 56 pt on iPhone,
        /// 50 pt here on Mac, where MaxKit tests run).
        @MainActor
        func testThePrimaryButtonIsAtLeast44PointsTall() {
            let card = OfficeFileCard(
                id: "call_1", name: "Report.docx", format: .docx, action: .created,
                summary: "4 sections", sizeBytes: 12_288,
                path: "~/Documents/Report.docx",
                openPath: (NSHomeDirectory() as NSString)
                    .appendingPathComponent("Documents/Report.docx"),
                fallback: fallback
            )
            let button = OfficeFileCardBlock(card).primaryButton.frame(width: 320)
            XCTAssertGreaterThanOrEqual(
                NSHostingController(rootView: button).view.fittingSize.height, 44)
        }
    #endif

    /// Task 915: the row truncates the stem, keeping the extension.
    func testTheRowNameSplitsOffItsExtension() {
        for (name, stem, ext) in [
            ("Report.docx", "Report", ".docx"), ("Q4.2026 budget.xlsx", "Q4.2026 budget", ".xlsx"),
            ("Notes", "Notes", ""), (".hidden", ".hidden", ""),
        ] {
            XCTAssertEqual(officeFileNameParts(name).stem, stem, name)
            XCTAssertEqual(officeFileNameParts(name).extension, ext, name)
        }
    }
}
