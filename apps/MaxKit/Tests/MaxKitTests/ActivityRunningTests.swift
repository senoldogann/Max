import Foundation
import XCTest
@testable import MaxKit

/// Rows for runs still in flight, which the app asks for with
/// `include_running=true`: how they decode and what their lines say.
final class ActivityRunningTests: XCTestCase {
    /// A running row decodes: the engine sends it only with
    /// `include_running=true`, with no tools used yet and no summary,
    /// even while it waits on an approval.
    func testRunningRowDecodesWithEmptyActionsAndApprovalID() throws {
        let json = ActivityTests.oneRowJSON
            .replacingOccurrences(of: "\"kind\": \"failed\"", with: "\"kind\": \"chat\"")
            .replacingOccurrences(of: "\"state\": \"failed\"", with: "\"state\": \"running\"")
            .replacingOccurrences(
                of: "\"icon\": \"alert\"",
                with: "\"icon\": \"chat\", \"actions\": [], \"approval_id\": \"ap-1\""
            )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.kind, .chat)
        XCTAssertEqual(item.state, .running)
        XCTAssertEqual(item.icon, .chat)
        XCTAssertEqual(item.approvalID, "ap-1")
        XCTAssertNil(item.approvalSummary)
        XCTAssertTrue(item.actions.isEmpty)
    }

    func testRunningRowWithToolsDecodesItsActions() throws {
        let json = ActivityTests.oneRowJSON
            .replacingOccurrences(of: "\"kind\": \"failed\"", with: "\"kind\": \"chat\"")
            .replacingOccurrences(of: "\"state\": \"failed\"", with: "\"state\": \"running\"")
            .replacingOccurrences(
                of: "\"icon\": \"alert\"",
                with: "\"icon\": \"chat\", \"actions\": [\"browsed_web\"]"
            )
        let items = try JSONDecoder().decode([ActivityItem].self, from: Data(json.utf8))
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.state, .running)
        XCTAssertEqual(item.actions, [.browsedWeb])
    }

    /// A running row never shows the engine's raw tool list in its detail:
    /// with no tool used yet the detail is the running word, in the
    /// owner's language.
    func testRunningRowDetailSaysRunning() {
        let item = ActivityItem(
            id: "a", conversationID: "c", kind: .chat,
            title: "Book the flight", titleKind: .prompt, detail: "browser_navigate",
            icon: .chat, time: Date(timeIntervalSince1970: 0), approvalID: nil,
            state: .running, approvalSummary: nil
        )
        XCTAssertEqual(
            activityDetailText(for: item, locale: Locale(identifier: "en_US")),
            "Running"
        )
        XCTAssertEqual(
            activityDetailText(for: item, locale: Locale(identifier: "tr")),
            "Çalışıyor"
        )
    }

    /// A running row's second line starts with the running word, then the
    /// tools it has used so far in words.
    func testRunningRowSecondaryTextStartsWithRunning() {
        var idle = ActivityItem(
            id: "a", conversationID: "c", kind: .chat,
            title: "Book the flight", titleKind: .prompt, detail: "",
            icon: .chat, time: Date(timeIntervalSince1970: 0), approvalID: nil,
            state: .running, approvalSummary: nil
        )
        XCTAssertEqual(
            activitySecondaryText(for: idle, locale: Locale(identifier: "en_US")),
            "Running"
        )
        XCTAssertEqual(
            activitySecondaryText(for: idle, locale: Locale(identifier: "tr")),
            "Çalışıyor"
        )
        idle.actions = [.browsedWeb]
        XCTAssertEqual(
            activitySecondaryText(for: idle, locale: Locale(identifier: "en_US")),
            "Running · Searched the web"
        )
    }
}
