import Foundation
import XCTest
@testable import MaxKit

/// What an activity row says Max did: the engine's `actions` names a closed
/// set of kinds, and the row shows them in words on its second line, under
/// what was asked. A kind this app does not know fails decoding.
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

    func testTheActionsAreWhatMaxDidInWords() {
        let item = Self.item(actions: [.browsedWeb, .readGoals])
        XCTAssertEqual(
            activityActionsText(for: item, locale: Locale(identifier: "tr")),
            "Web’de araştırdı, Hedeflerine baktı"
        )
        XCTAssertEqual(
            activityActionsText(for: item, locale: Locale(identifier: "en_US")),
            "Searched the web, Looked at your goals"
        )
    }

    func testEveryActionKindHasItsOwnWords() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        let expected: [(ActivityActionKind, String, String)] = [
            (.browsedWeb, "Searched the web", "Web’de araştırdı"),
            (.usedMac, "Used your Mac", "Mac’ini kullandı"),
            (.readGoals, "Looked at your goals", "Hedeflerine baktı"),
            (.updatedGoals, "Updated your goals", "Hedeflerini güncelledi"),
            (.readMemory, "Looked at past chats", "Geçmiş sohbetlere baktı"),
            (.updatedMemory, "Updated its memory", "Hafızasını güncelledi"),
            (.replied, "Replied", "Yanıtladı"),
        ]
        for (kind, englishText, turkishText) in expected {
            XCTAssertEqual(activityActionText(for: kind, locale: english), englishText)
            XCTAssertEqual(activityActionText(for: kind, locale: turkish), turkishText)
        }
    }

    func testARowWithoutActionsHasNoSecondLineOfItsOwn() {
        let item = Self.item(actions: [])
        XCTAssertEqual(activityActionsText(for: item, locale: Locale(identifier: "en_US")), "")
        XCTAssertNil(activitySecondaryText(for: item, locale: Locale(identifier: "en_US")))
    }

    func testTheSecondLineNeverNamesTheMainChat() {
        var item = Self.item(actions: [.browsedWeb, .replied])
        item.isMainChat = true
        item.conversationTitle = "Main"
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "tr")),
            "Web’de araştırdı"
        )
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "en_US")),
            "Searched the web"
        )
    }

    func testTheSecondLineNamesTheSideChatThenWhatMaxDid() {
        var item = Self.item(actions: [.usedMac, .replied])
        item.conversationTitle = "Trip planning"
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "en_US")),
            "Trip planning · Used your Mac"
        )
    }

    func testRepliedAloneLeavesOnlyTheSideChatOrNothing() {
        var item = Self.item(actions: [.replied])
        XCTAssertEqual(activitySecondaryText(for: item, locale: Locale(identifier: "en_US")), "")
        item.isMainChat = true
        XCTAssertEqual(activitySecondaryText(for: item, locale: Locale(identifier: "en_US")), "")
        item.isMainChat = false
        item.conversationTitle = "Trip planning"
        XCTAssertEqual(
            activitySecondaryText(for: item, locale: Locale(identifier: "en_US")),
            "Trip planning"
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
