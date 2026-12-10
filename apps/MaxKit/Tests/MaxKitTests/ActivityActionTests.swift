import Foundation
import XCTest
@testable import MaxKit

/// What an activity row says Max did: the engine's `actions` names a closed
/// set of kinds, the row shows them in words, and the chat's own title drops
/// to the second line. A kind this app does not know fails decoding.
final class ActivityActionTests: XCTestCase {

    // MARK: - Decoding

    func testActionsDecodeInTheEngineOrder() throws {
        let items = try JSONDecoder().decode(
            [ActivityItem].self, from: Data(Self.oneRowJSON.utf8)
        )
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.actions, [.browsedWeb, .readGoals])
    }

    func testAnUnknownActionFailsWithAClearError() {
        let json = Self.oneRowJSON.replacingOccurrences(of: "\"browsed_web\"", with: "\"teleport\"")
        XCTAssertThrowsError(try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))) {
            error in
            XCTAssertEqual(error as? ActivityMappingError, .unknownAction("teleport"))
            XCTAssertEqual(
                (error as? ActivityMappingError)?.errorDescription,
                String(
                    localized: LocalizedStringResource(
                        "the activity feed returned an unknown action: \("teleport")",
                        table: activityActionsTable,
                        locale: Locale(identifier: "en_US"),
                        bundle: .module
                    )
                )
            )
        }
    }

    func testARowFromAnOlderEngineWithoutActionsDecodesToNone() throws {
        let json = Self.oneRowJSON.replacingOccurrences(of: "\"actions\": [\"browsed_web\", \"read_goals\"],", with: "")
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertTrue(item.actions.isEmpty)
    }

    // MARK: - The row's words

    func testTheTitleIsWhatMaxDid() {
        let item = Self.item(actions: [.browsedWeb, .readGoals])
        XCTAssertEqual(
            activityActionTitleText(for: item, locale: Locale(identifier: "tr")),
            "Web'de araştırdı, Hedeflerine baktı"
        )
        XCTAssertEqual(
            activityActionTitleText(for: item, locale: Locale(identifier: "en_US")),
            "Searched the web, Looked at your goals"
        )
    }

    func testEveryActionKindHasItsOwnWords() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let expected: [(ActivityActionKind, String, String)] = [
            (.browsedWeb, "Searched the web", "Web'de araştırdı"),
            (.usedMac, "Used your Mac", "Mac'ini kullandı"),
            (.readGoals, "Looked at your goals", "Hedeflerine baktı"),
            (.updatedGoals, "Updated your goals", "Hedeflerini güncelledi"),
            (.updatedMemory, "Updated its memory", "Hafızasını güncelledi"),
            (.replied, "Replied", "Yanıtladı"),
        ]
        for (kind, englishText, turkishText) in expected {
            XCTAssertEqual(activityActionText(for: kind, locale: english), englishText)
            XCTAssertEqual(activityActionText(for: kind, locale: turkish), turkishText)
        }
    }

    func testARowWithoutActionsKeepsItsOwnTitle() {
        let item = Self.item(actions: [])
        XCTAssertEqual(
            activityActionTitleText(for: item, locale: Locale(identifier: "en_US")),
            "Book the flight"
        )
        XCTAssertNil(activitySecondaryText(for: item, locale: Locale(identifier: "en_US")))
    }

    func testTheChatTitleBecomesTheSecondLine() {
        let item = Self.item(actions: [.browsedWeb])
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "en_US")),
            "Book the flight"
        )
    }

    // MARK: - Helpers

    private static func item(actions: [ActivityActionKind]) -> ActivityItem {
        var item = ActivityItem(
            id: "7bb8202cb28c467f8fecab7b3c0eed37",
            conversationID: "bf38a1a31b234dbdac5a616ebfc84ab0",
            kind: .chat,
            title: "Book the flight",
            titleKind: .prompt,
            detail: "browser_navigate, goal_list",
            icon: .chat,
            time: Date(timeIntervalSince1970: 0),
            approvalID: nil,
            state: .finished,
            approvalSummary: nil
        )
        item.actions = actions
        return item
    }

    private static let oneRowJSON = #"""
    [
      {
        "id": "7bb8202cb28c467f8fecab7b3c0eed37",
        "conversation_id": "bf38a1a31b234dbdac5a616ebfc84ab0",
        "kind": "chat",
        "title": "Book the flight",
        "title_kind": "prompt",
        "detail": "browser_navigate, goal_list",
        "actions": ["browsed_web", "read_goals"],
        "icon": "chat",
        "state": "finished",
        "approval_summary": null,
        "time": "2026-12-10T04:02:37.002134+00:00"
      }
    ]
    """#
}
