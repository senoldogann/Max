import Foundation
import XCTest
@testable import MaxKit

/// The status line the menu bar item shows, and the `ActiveRun` model it counts.
final class MenuBarStatusTests: XCTestCase {

    private func run(_ id: String, scheduleID: String? = nil) -> ActiveRun {
        ActiveRun(
            id: id,
            conversationID: "conversation-1",
            scheduleID: scheduleID,
            createdAt: "2026-12-10T09:00:00Z"
        )
    }

    func testActiveRunDecodesTheEngineFields() throws {
        let json = """
            [
              {
                "id": "run-1",
                "conversation_id": "conversation-1",
                "schedule_id": null,
                "created_at": "2026-12-10T09:00:00Z"
              },
              {
                "id": "run-2",
                "conversation_id": "conversation-2",
                "schedule_id": "schedule-1",
                "created_at": "2026-12-10T09:01:00Z"
              }
            ]
            """
        let runs = try JSONDecoder().decode([ActiveRun].self, from: Data(json.utf8))
        XCTAssertEqual(runs.map(\.id), ["run-1", "run-2"])
        XCTAssertEqual(runs[0].conversationID, "conversation-1")
        XCTAssertNil(runs[0].scheduleID)
        XCTAssertEqual(runs[1].scheduleID, "schedule-1")
        XCTAssertEqual(runs[1].createdAt, "2026-12-10T09:01:00Z")
    }

    /// Before the first poll the app knows nothing, so it must not claim maxd is down.
    func testBeforeTheFirstPollTheStatusIsUnknown() {
        let status = menuBarStatus(hasPolled: false, isConnected: true, activeRuns: [])
        XCTAssertEqual(status, .unknown)
        XCTAssertEqual(status.title, "Max")
        XCTAssertEqual(status.icon, .circleDot)
        XCTAssertEqual(status.tint, .textTertiary)
        XCTAssertEqual(status.runCount, 0)
        XCTAssertFalse(status.hasRuns)
    }

    func testConnectedWithNoRunsIsIdle() {
        let status = menuBarStatus(hasPolled: true, isConnected: true, activeRuns: [])
        XCTAssertEqual(status, .idle)
        XCTAssertEqual(status.title, String(localized: "Max is idle", bundle: .module))
        XCTAssertEqual(status.icon, .circleDot)
        XCTAssertEqual(status.tint, .textSecondary)
        XCTAssertEqual(status.runCount, 0)
        XCTAssertFalse(status.hasRuns)
    }

    func testConnectedWithOneRunIsWorkingAndSaysRun() {
        let status = menuBarStatus(hasPolled: true, isConnected: true, activeRuns: [run("run-1")])
        XCTAssertEqual(status, .working(count: 1))
        XCTAssertEqual(status.title, String(localized: "Max is working · \(1) tasks", bundle: .module))
        XCTAssertEqual(status.icon, .zap)
        XCTAssertEqual(status.tint, .statusBlue)
        XCTAssertEqual(status.runCount, 1)
        XCTAssertTrue(status.hasRuns)
    }

    func testConnectedWithTwoRunsSaysRuns() {
        let status = menuBarStatus(
            hasPolled: true,
            isConnected: true,
            activeRuns: [run("run-1"), run("run-2", scheduleID: "schedule-1")]
        )
        XCTAssertEqual(status, .working(count: 2))
        XCTAssertEqual(status.title, String(localized: "Max is working · \(2) tasks", bundle: .module))
        XCTAssertEqual(status.runCount, 2)
    }

    func testDisconnectedWinsOverAnyRuns() {
        let status = menuBarStatus(hasPolled: true, isConnected: false, activeRuns: [run("run-1")])
        XCTAssertEqual(status, .notRunning)
        XCTAssertEqual(status.title, String(localized: "Max is not running", bundle: .module))
        XCTAssertEqual(status.icon, .alert)
        XCTAssertEqual(status.tint, .destructive)
        XCTAssertEqual(status.runCount, 0)
        XCTAssertFalse(status.hasRuns)
    }

    func testTheStopQuestionNamesTheRunCount() {
        XCTAssertEqual(stopEverythingQuestion(count: 1), String(localized: "Stop \(1) tasks?", bundle: .module))
        XCTAssertEqual(stopEverythingQuestion(count: 3), String(localized: "Stop \(3) tasks?", bundle: .module))
    }

    /// The status titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testStatusTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Max is idle"), "Max is idle")
        XCTAssertEqual(englishString("Max is working · \(1) tasks"), "Max is working · 1 task")
        XCTAssertEqual(englishString("Max is working · \(2) tasks"), "Max is working · 2 tasks")
        XCTAssertEqual(englishString("Max is not running"), "Max is not running")
        XCTAssertEqual(englishString("Stop \(1) tasks?"), "Stop 1 task?")
        XCTAssertEqual(englishString("Stop \(3) tasks?"), "Stop 3 tasks?")
    }

    /// After a stop the poll comes back empty, so the status falls back to idle.
    func testAfterAStopWithNoRunsLeftTheStatusIsIdle() {
        let status = menuBarStatus(hasPolled: true, isConnected: true, activeRuns: [])
        XCTAssertEqual(status, .idle)
        XCTAssertFalse(status.hasRuns)
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
