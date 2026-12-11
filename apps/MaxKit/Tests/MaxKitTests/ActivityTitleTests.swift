import Foundation
import XCTest
@testable import MaxKit

/// What an activity row's title is: what was asked, named by the first
/// line of the owner's message that started the run. The engine's
/// `title_kind` decides whether the row shows that or a localized
/// fallback from the catalog, and a row without it fails to decode.
final class ActivityTitleTests: XCTestCase {

    // MARK: - Decoding

    func testAnUnknownTitleKindFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"title_kind\": \"prompt\"", with: "\"title_kind\": \"named\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? ActivityMappingError, .unknownTitleKind("named"))
            XCTAssertEqual(
                (error as? ActivityMappingError)?.errorDescription,
                String(localized: "the activity feed returned an unknown title kind: \("named")", bundle: .module)
            )
        }
    }

    func testARowWithoutItsTitleKindFailsToDecode() {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"title_kind\": \"prompt\",", with: ""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertTrue(error is DecodingError)
        }
    }

    // MARK: - Row title text

    func testPromptRowTitleShowsThePrompt() {
        let item = ActivityItem(
            id: "s",
            conversationID: "c",
            kind: .scheduled,
            title: "Check the inbox",
            titleKind: .prompt,
            detail: "Waiting for your approval: Send: \"click\", host \"mail.example\"",
            icon: .clock,
            time: Date(timeIntervalSince1970: 0),
            approvalID: "ap-1",
            state: .waiting,
            approvalSummary: "Send: \"click\", host \"mail.example\""
        )
        XCTAssertEqual(activityTitleText(for: item, locale: Locale(identifier: "tr")), "Check the inbox")
        XCTAssertEqual(activityTitleText(for: item, locale: Locale(identifier: "en_US")), "Check the inbox")
    }

    func testFallbackRowTitlesAreLocalized() {
        func item(kind: ActivityTitleKind, title: String) -> ActivityItem {
            ActivityItem(
                id: "a", conversationID: "c", kind: .scheduled,
                title: title, titleKind: kind, detail: "",
                icon: .clock, time: Date(timeIntervalSince1970: 0), approvalID: nil,
                state: .finished, approvalSummary: nil
            )
        }
        let turkish = Locale(identifier: "tr")
        let english = Locale(identifier: "en_US")
        XCTAssertEqual(activityTitleText(for: item(kind: .scheduled, title: "Scheduled work"), locale: turkish), "Zamanlanmış iş")
        XCTAssertEqual(activityTitleText(for: item(kind: .scheduled, title: "Scheduled work"), locale: english), "Scheduled work")
        XCTAssertEqual(activityTitleText(for: item(kind: .chat, title: "Chat"), locale: turkish), "Ana sohbet")
        XCTAssertEqual(activityTitleText(for: item(kind: .chat, title: "Chat"), locale: english), "Chat")
        XCTAssertEqual(
            activityTitleText(for: item(kind: .restarted, title: "Max restarted before this finished"), locale: turkish),
            "Max bu iş bitmeden yeniden başladı"
        )
        XCTAssertEqual(
            activityTitleText(for: item(kind: .restarted, title: "Max restarted before this finished"), locale: english),
            "Max restarted before this finished"
        )
        XCTAssertEqual(activityTitleText(for: item(kind: .memoryTidy, title: "Tidy up memory"), locale: turkish), "Hafızayı düzenle")
        XCTAssertEqual(activityTitleText(for: item(kind: .memoryTidy, title: "Tidy up memory"), locale: english), "Tidy up memory")
    }

    func testALongPromptTitleIsCutToSixtyCharacters() {
        XCTAssertEqual(activityPromptTitle(String(repeating: "x", count: 80)), String(repeating: "x", count: 59) + "…")
        XCTAssertEqual(activityPromptTitle(String(repeating: "x", count: 60)).count, 60)
    }

    func testAPromptTitleIsItsFirstLineOnly() {
        XCTAssertEqual(activityPromptTitle("  Book   the flight \ntomorrow morning"), "Book the flight")
        XCTAssertEqual(activityPromptTitle("\n\n  Book the flight"), "Book the flight")
        XCTAssertEqual(activityPromptTitle("   \n  "), "")
    }

    func testAnEmptyPromptFallsBackToTheSideChatTitle() {
        var item = ActivityItem(
            id: "a", conversationID: "c", kind: .chat,
            title: "", titleKind: .chat, detail: "",
            icon: .chat, time: Date(timeIntervalSince1970: 0), approvalID: nil,
            state: .finished, approvalSummary: nil
        )
        item.conversationTitle = "Trip planning"
        XCTAssertEqual(activityTitleText(for: item, locale: Locale(identifier: "tr")), "Trip planning")
        item.isMainChat = true
        XCTAssertEqual(activityTitleText(for: item, locale: Locale(identifier: "tr")), "Ana sohbet")
    }

    func testTheChatItCameFromDecodesAndAnOlderRowDefaults() throws {
        let json = Self.oneRowJSON.replacingOccurrences(
            of: "\"time\"", with: "\"conversation_title\": \"Trip planning\", \"is_main_chat\": true, \"time\""
        )
        let item = try XCTUnwrap(JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8)).first)
        XCTAssertEqual(item.conversationTitle, "Trip planning")
        XCTAssertTrue(item.isMainChat)
        let older = try XCTUnwrap(JSONDecoder().decode([ActivityItem].self, from: Data(Self.oneRowJSON.utf8)).first)
        XCTAssertNil(older.conversationTitle)
        XCTAssertFalse(older.isMainChat)
    }

    // MARK: - English copy

    /// The mapping error's English copy, resolved from the catalog in
    /// en_US: the description above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testTitleKindErrorDescriptionIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("the activity feed returned an unknown title kind: \("named")"),
            "the activity feed returned an unknown title kind: named"
        )
    }

    // MARK: - Helpers

    private static let oneRowJSON = #"""
    [
      {
        "id": "7bb8202cb28c467f8fecab7b3c0eed37",
        "conversation_id": "bf38a1a31b234dbdac5a616ebfc84ab0",
        "kind": "failed",
        "title": "do the thing",
        "title_kind": "prompt",
        "detail": "provider is down",
        "icon": "alert",
        "state": "failed",
        "approval_summary": null,
        "time": "2026-12-10T04:02:37.002134+00:00"
      }
    ]
    """#
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
