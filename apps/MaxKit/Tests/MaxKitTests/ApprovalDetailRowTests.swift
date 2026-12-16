import Foundation
import XCTest
@testable import MaxKit

/// The approval card's detail rows: one Category row per covered category,
/// action words, bundle ids and masked sensitive values.
final class ApprovalDetailRowTests: ApprovalTestCase {

    /// The card shows one Category row per covered category: the engine's
    /// single Category detail row is replaced by the full set at its
    /// position, and with no details the category rows stand alone.
    func testCardRowsShowEveryCategory() {
        let categories: [ApprovalCategory] = [.desktopControl, .send]
        let english = Locale(identifier: "en_US")

        let withDetails = approvalCardRows(
            categories: categories,
            details: [
                ApprovalDetail(label: "App", value: "Mail"),
                ApprovalDetail(label: "Category", value: "Send"),
                ApprovalDetail(label: "Button", value: "Send now"),
            ],
            locale: english
        )
        XCTAssertEqual(
            withDetails.map(\.label),
            ["App", "Category", "Category", "Button"]
        )
        XCTAssertEqual(
            withDetails.map(\.value),
            ["Mail", "Mac control", "Send", "Send now"]
        )

        let bare = approvalCardRows(categories: categories, details: [], locale: english)
        XCTAssertEqual(bare.map(\.label), ["Category", "Category"])
        XCTAssertEqual(bare.map(\.value), ["Mac control", "Send"])

        let single = approvalCardRows(categories: [.send], details: [], locale: english)
        XCTAssertEqual(single.count, 1)
        XCTAssertEqual(single[0].value, "Send")
    }

    func testActionIDsReadAsWordsInBothLanguages() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(approvalActionLabel("click", locale: english), "Click")
        XCTAssertEqual(approvalActionLabel("press", locale: english), "Press a key")
        XCTAssertEqual(approvalActionLabel("memory_append", locale: english), "Append to memory")
        let sent: [(String, String)] = [
            ("upload", "Upload a file"), ("upload_run_file", "Upload a downloaded file"),
            ("memory_write", "Rewrite memory"), ("memory_recall", "Read memory"),
            ("goal_list", "Read goals"), ("goal_create", "Create a goal"),
            ("goal_update_progress", "Update a goal"), ("schedule_list", "Read schedules"),
            ("schedule_create", "Create a schedule"), ("schedule_delete", "Delete a schedule"),
            ("read", "Read"), ("send", "Send"),
        ]
        for (id, words) in sent {
            XCTAssertEqual(approvalActionLabel(id, locale: english), words, id)
            XCTAssertNotEqual(approvalActionLabel(id, locale: turkish), "Eylem", id)
            XCTAssertNotEqual(approvalActionLabel(id, locale: turkish), words, id)
        }
        XCTAssertEqual(approvalActionLabel("frobnicate", locale: english), "Act")
        XCTAssertEqual(approvalActionLabel("click", locale: turkish), "Tıklama")
        XCTAssertEqual(approvalActionLabel("frobnicate", locale: turkish), "Eylem")
    }

    func testCardRowsKeepTheExactBundleIDAndNameTheAction() {
        let english = Locale(identifier: "en_US")
        let rows = approvalCardRows(
            categories: [.desktopControl],
            details: [
                ApprovalDetail(label: "App", value: "com.apple.Safari"),
                ApprovalDetail(label: "Action", value: "click"),
                ApprovalDetail(label: "Action", value: "frobnicate"),
            ],
            locale: english
        )
        XCTAssertEqual(rows.map(\.label), ["Category", "App", "Action", "Action"])
        XCTAssertEqual(rows.map(\.value), ["Mac control", "com.apple.Safari", "Click", "Act"])
    }

    func testDetailRowsMaskSensitiveValuesAndLocalizeLabels() {
        let rows = approvalDetailRows(
            [
                ApprovalDetail(label: "Site", value: "shop.example"),
                ApprovalDetail(label: "Typed text", value: "secret", sensitive: true),
                ApprovalDetail(label: "Custom", value: "kept"),
            ],
            locale: Locale(identifier: "tr")
        )
        XCTAssertEqual(rows[0], ApprovalDetailRow(label: "Site", value: "shop.example"))
        XCTAssertEqual(rows[1].label, "Yazılan metin")
        XCTAssertEqual(rows[1].value, "••••••••")
        XCTAssertEqual(rows[2], ApprovalDetailRow(label: "Custom", value: "kept"))
    }

    /// Task 718: the compact chat card shows the command itself and
    /// no category or home-folder line; a folder away from home
    /// stays, and the expanded rows keep every other detail.
    func testCompactLinesShowTheCommandAndFoldCategoryAndHomeFolder() {
        let english = Locale(identifier: "en_US")
        let home = [
            ApprovalDetail(label: "Command 1/2", value: "uptime; ", kind: "command"),
            ApprovalDetail(label: "Command 2/2", value: "ps", kind: "command"),
            ApprovalDetail(label: "Folder", value: "/Users/owner"),
            ApprovalDetail(label: "Category", value: "Run commands"),
        ]
        XCTAssertEqual(
            approvalCompactLines(details: home, locale: english), ["uptime; ps"]
        )
        XCTAssertEqual(
            approvalExpandedRows(details: home, locale: english).map(\.label),
            ["Command 1/2", "Command 2/2"]
        )

        var away = home
        away[2] = ApprovalDetail(label: "Folder", value: "/Users/owner/project")
        XCTAssertEqual(
            approvalCompactLines(details: away, locale: english),
            ["uptime; ps", "/Users/owner/project"]
        )
        XCTAssertTrue(isHomeFolderPath("~"))
        XCTAssertTrue(isHomeFolderPath("/Users/owner/"))
        XCTAssertFalse(isHomeFolderPath("/Users/owner/project"))
        XCTAssertFalse(isHomeFolderPath("/"))
    }

    /// A non-command approval folds to its target, masked when the
    /// target row is sensitive.
    func testCompactLinesShowTheTargetMaskedWhenSensitive() {
        let english = Locale(identifier: "en_US")
        XCTAssertEqual(
            approvalCompactLines(
                details: [
                    ApprovalDetail(label: "Site", value: "shop.example"),
                    ApprovalDetail(label: "Category", value: "Web browsing"),
                ],
                locale: english
            ),
            ["shop.example"]
        )
        XCTAssertEqual(
            approvalCompactLines(
                details: [ApprovalDetail(label: "Typed text", value: "secret", sensitive: true)],
                locale: english
            ),
            ["••••••••"]
        )
    }
}
