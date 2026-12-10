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

    func testConnectedWithNoRunsIsIdle() {
        let status = menuBarStatus(isConnected: true, activeRuns: [])
        XCTAssertEqual(status, .idle)
        XCTAssertEqual(status.title, "Max is idle")
        XCTAssertEqual(status.icon, .circleDot)
        XCTAssertEqual(status.tint, .textSecondary)
        XCTAssertFalse(status.hasRuns)
    }

    func testConnectedWithOneRunIsWorkingAndSaysRun() {
        let status = menuBarStatus(isConnected: true, activeRuns: [run("run-1")])
        XCTAssertEqual(status, .working(count: 1))
        XCTAssertEqual(status.title, "Max is working (1 run)")
        XCTAssertEqual(status.icon, .zap)
        XCTAssertEqual(status.tint, .statusBlue)
        XCTAssertTrue(status.hasRuns)
    }

    func testConnectedWithTwoRunsSaysRuns() {
        let status = menuBarStatus(
            isConnected: true,
            activeRuns: [run("run-1"), run("run-2", scheduleID: "schedule-1")]
        )
        XCTAssertEqual(status, .working(count: 2))
        XCTAssertEqual(status.title, "Max is working (2 runs)")
    }

    func testDisconnectedWinsOverAnyRuns() {
        let status = menuBarStatus(isConnected: false, activeRuns: [run("run-1")])
        XCTAssertEqual(status, .notRunning)
        XCTAssertEqual(status.title, "Max is not running")
        XCTAssertEqual(status.icon, .alert)
        XCTAssertEqual(status.tint, .destructive)
        XCTAssertFalse(status.hasRuns)
    }
}
