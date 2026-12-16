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
        let status = menuBarStatus(
            hasPolled: false, isConnected: true, activeRuns: [], needsYou: 0
        )
        XCTAssertEqual(status, .unknown)
        XCTAssertEqual(status.title, "Max")
        XCTAssertEqual(status.icon, .circleDot)
        XCTAssertNil(status.statusDot)
    }

    func testConnectedWithNoRunsIsIdle() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: true, activeRuns: [], needsYou: 0
        )
        XCTAssertEqual(status, .idle)
        XCTAssertEqual(status.title, String(localized: "Max is idle", table: "MenuBar", bundle: .module))
        XCTAssertEqual(status.icon, .circleDot)
        XCTAssertEqual(status.statusDot, .statusGreen)
    }

    func testConnectedWithOneRunIsWorkingAndSaysRun() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: true, activeRuns: [run("run-1")], needsYou: 0
        )
        XCTAssertEqual(status, .working(count: 1))
        XCTAssertEqual(status.title, String(localized: "Max is working · \(1) tasks", table: "MenuBar", bundle: .module))
        XCTAssertEqual(status.icon, .zap)
        XCTAssertEqual(status.statusDot, .statusBlue)
    }

    func testConnectedWithTwoRunsSaysRuns() {
        let status = menuBarStatus(
            hasPolled: true,
            isConnected: true,
            activeRuns: [run("run-1"), run("run-2", scheduleID: "schedule-1")],
            needsYou: 0
        )
        XCTAssertEqual(status, .working(count: 2))
        XCTAssertEqual(status.title, String(localized: "Max is working · \(2) tasks", table: "MenuBar", bundle: .module))
    }

    func testDisconnectedWinsOverAnyRuns() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: false, activeRuns: [run("run-1")], needsYou: 0
        )
        XCTAssertEqual(status, .notRunning)
        XCTAssertEqual(status.title, String(localized: "Max is not running", table: "MenuBar", bundle: .module))
        XCTAssertEqual(status.icon, .alert)
        XCTAssertEqual(status.statusDot, .destructive)
    }

    /// A waiting approval is what the owner has to act on, so it outranks the
    /// working state of the run that waits on it.
    func testAWaitingApprovalOutranksWorking() {
        let status = menuBarStatus(
            hasPolled: true,
            isConnected: true,
            activeRuns: [run("run-1"), run("run-2")],
            needsYou: 1
        )
        XCTAssertEqual(status, .needsYou(count: 1))
        XCTAssertEqual(status.title, String(localized: "Max needs you · \(1) approvals", table: "MenuBar", bundle: .module))
        XCTAssertEqual(status.icon, .bell)
        XCTAssertEqual(status.statusDot, .statusAmber)
    }

    func testTwoWaitingApprovalsCountTwo() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: true, activeRuns: [], needsYou: 2
        )
        XCTAssertEqual(status, .needsYou(count: 2))
        XCTAssertEqual(status.title, String(localized: "Max needs you · \(2) approvals", table: "MenuBar", bundle: .module))
    }

    /// A lost engine knows nothing about approvals, so "not running" stays.
    func testADisconnectedPollNeverClaimsNeedsYou() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: false, activeRuns: [], needsYou: 3
        )
        XCTAssertEqual(status, .notRunning)
    }

    func testTheStopQuestionNamesTheRunCount() {
        XCTAssertEqual(stopEverythingQuestion(count: 1), String(localized: "Stop \(1) tasks?", table: "MenuBar", bundle: .module))
        XCTAssertEqual(stopEverythingQuestion(count: 3), String(localized: "Stop \(3) tasks?", table: "MenuBar", bundle: .module))
    }

    /// The Dock badge carries the needs-you count, and clears at zero.
    func testTheDockBadgeIsTheNeedsYouCount() {
        XCTAssertNil(dockBadgeLabel(needsYou: 0))
        XCTAssertEqual(dockBadgeLabel(needsYou: 1), "1")
        XCTAssertEqual(dockBadgeLabel(needsYou: 12), "12")
    }

    /// The status titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testStatusTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Max is idle", table: "MenuBar"), "Max is idle")
        XCTAssertEqual(englishString("Max is working · \(1) tasks", table: "MenuBar"), "Max is working · 1 task")
        XCTAssertEqual(englishString("Max is working · \(2) tasks", table: "MenuBar"), "Max is working · 2 tasks")
        XCTAssertEqual(englishString("Max is not running", table: "MenuBar"), "Max is not running")
        XCTAssertEqual(englishString("Max needs you · \(1) approvals", table: "MenuBar"), "Max needs you · 1 approval")
        XCTAssertEqual(englishString("Max needs you · \(2) approvals", table: "MenuBar"), "Max needs you · 2 approvals")
        XCTAssertEqual(englishString("Stop \(1) tasks?", table: "MenuBar"), "Stop 1 task?")
        XCTAssertEqual(englishString("Stop \(3) tasks?", table: "MenuBar"), "Stop 3 tasks?")
    }

    /// The run line's phase (task 617): newest run, approvals outrank.
    func testRunPhaseFollowsTheNewestRunAndWaitingApprovals() {
        var queued = run("run-1")
        queued.status = .queued
        var running = run("run-2")
        running.createdAt = "2026-12-10T09:05:00Z"
        running.status = .running
        XCTAssertNil(menuBarRunPhase(activeRuns: [], needsYou: 0))
        XCTAssertEqual(menuBarRunPhase(activeRuns: [queued], needsYou: 0), .starting)
        XCTAssertEqual(menuBarRunPhase(activeRuns: [queued, running], needsYou: 0), .working)
        XCTAssertEqual(menuBarRunPhase(activeRuns: [running], needsYou: 1), .asking)
        XCTAssertEqual(menuBarRunPhase(activeRuns: [], needsYou: 1), .asking)
    }

    /// After a stop the poll comes back empty, so the status falls back to idle.
    func testAfterAStopWithNoRunsLeftTheStatusIsIdle() {
        let status = menuBarStatus(
            hasPolled: true, isConnected: true, activeRuns: [], needsYou: 0
        )
        XCTAssertEqual(status, .idle)
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
