import Foundation
import XCTest
@testable import MaxKit

/// Task 361: the full-text gate, the visible-placeholder transform, the
/// card preview and the optional `full_text` decoding. The sheet itself
/// is covered by the UI tests by identifier; these cover the pure rules
/// every surface shares.
final class ApprovalFullTextTests: XCTestCase {

    private let long = ApprovalFullTextRow(
        label: "Text", value: String(repeating: "Always answer in Turkish.\n", count: 40)
    )
    private let excerpt = ApprovalDetail(
        label: "Text", value: "Always answer in Turkish.…", kind: "detail"
    )

    func testShortTextFitsThePreviewAndNeedsNoSheet() {
        XCTAssertFalse(approvalFullTextIsCut("Likes green tea."))
        XCTAssertFalse(approvalFullTextIsCut("one\ntwo\nthree"))
        XCTAssertTrue(approvalFullTextIsCut(long.value))
        XCTAssertTrue(approvalFullTextIsCut((1...7).map { "line \($0)" }.joined(separator: "\n")))
        XCTAssertEqual(approvalFullTextPreview("Likes green tea."), "Likes green tea.")
        XCTAssertTrue(approvalFullTextPreview(long.value).hasSuffix("…"))
    }

    func testHiddenCharactersRenderAsVisiblePlaceholders() {
        XCTAssertEqual(visibleApprovalText("a\u{202E}b"), "a⟨U+202E⟩b")
        XCTAssertEqual(visibleApprovalText("a\u{200B}b"), "a⟨U+200B⟩b")
        XCTAssertEqual(visibleApprovalText("a\u{0007}b"), "a⟨U+0007⟩b")
        XCTAssertEqual(visibleApprovalText("\tindented  "), "→   indented··")
        XCTAssertEqual(visibleApprovalText("line\r\nnext"), "line⟨CR⟩\nnext")
        XCTAssertEqual(visibleApprovalText("plain text"), "plain text")
    }

    @MainActor
    func testAllowOpensOnlyAfterTheCutTextIsRead() {
        let id = "approval-\(UUID().uuidString)"
        XCTAssertFalse(
            approvalFullTextGateOpen(approvalID: id, details: [excerpt], fullText: [long])
        )
        ApprovalFullTextGate.shared.markRead(approvalID: id, row: long)
        XCTAssertTrue(
            approvalFullTextGateOpen(approvalID: id, details: [excerpt], fullText: [long])
        )
        // A changed value is a new text to read.
        var changed = long
        changed.value += "One more line.\n"
        XCTAssertFalse(
            approvalFullTextGateOpen(approvalID: id, details: [excerpt], fullText: [changed])
        )
        // Another approval does not inherit the read state.
        XCTAssertFalse(
            approvalFullTextGateOpen(approvalID: "other", details: [excerpt], fullText: [long])
        )
    }

    @MainActor
    func testShortSensitiveAndOrdinaryRowsNeverGate() {
        let short = ApprovalFullTextRow(label: "Text", value: "short")
        let sensitive = ApprovalFullTextRow(label: "Adds", value: long.value, sensitive: true)
        let ordinary = ApprovalDetail(label: "Site", value: "example.com", kind: "detail")
        XCTAssertTrue(
            approvalFullTextGateOpen(
                approvalID: "a", details: [ordinary], fullText: [short, sensitive]
            )
        )
    }

    @MainActor
    func testAnUnknownKindWithALongValueNeverOpens() {
        let unknown = ApprovalDetail(
            label: "Text", value: String(repeating: "x", count: 281), kind: "from_the_future"
        )
        XCTAssertFalse(approvalFullTextGateOpen(approvalID: "a", details: [unknown], fullText: []))
        XCTAssertFalse(
            approvalFullTextGateOpen(approvalID: "a", details: [unknown], fullText: [long])
        )
    }

    /// The verbatim row previews in place of the excerpt row with the
    /// same label; without `full_text` the excerpt stands as today, and
    /// an unmatched full-text row is never hidden.
    func testFullTextPreviewsInPlaceOfTheExcerptRow() {
        let english = Locale(identifier: "en")
        let rows = approvalDetailRows([excerpt], fullText: [long], locale: english)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].label, "Text")
        XCTAssertEqual(rows[0].value, approvalFullTextPreview(long.value))
        let bare = approvalDetailRows([excerpt], locale: english)
        XCTAssertEqual(bare[0].value, excerpt.value)
        let unmatched = approvalDetailRows([], fullText: [long], locale: english)
        XCTAssertEqual(unmatched.count, 1)
        XCTAssertEqual(unmatched[0].value, approvalFullTextPreview(long.value))
    }

    /// `full_text` decodes when sent and reads as absent from an older
    /// engine, on the approval routes and the run event alike.
    func testFullTextDecodesAndAbsenceIsTolerated() throws {
        let base = #""id":"a1","run_id":"r1","tool":"memory_write","category":"memory_append","summary":"Remember","status":"pending","created_at":"2026-12-15T00:00:00+00:00""#
        let withText = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                "{\(base),\"full_text\":[{\"label\":\"Text\",\"value\":\"whole\",\"sensitive\":false}]}"
                    .utf8
            )
        )
        XCTAssertEqual(withText.fullText, [ApprovalFullTextRow(label: "Text", value: "whole")])
        let without = try JSONDecoder().decode(Approval.self, from: Data("{\(base)}".utf8))
        XCTAssertNil(without.fullText)

        let event = try JSONDecoder().decode(
            RunEvent.self,
            from: Data(
                #"{"type":"approval_requested","approval_id":"a1","category":"memory_append","summary":"Remember","full_text":[{"label":"Adds","value":"line"}]}"#
                    .utf8
            )
        )
        guard case .approvalRequested(let request) = event else {
            return XCTFail("expected an approval request")
        }
        XCTAssertEqual(request.fullText, [ApprovalFullTextRow(label: "Adds", value: "line")])
    }
}
