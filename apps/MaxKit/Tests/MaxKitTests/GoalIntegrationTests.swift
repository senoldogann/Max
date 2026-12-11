import Foundation
import XCTest
@testable import MaxKit

/// Goal create, list, update and delete against a real maxd. Skipped unless both
/// `MAX_INTEGRATION_URL` and `MAX_INTEGRATION_TOKEN` are set, so CI without
/// a running engine stays green.
final class GoalIntegrationTests: XCTestCase {

    private func makeClient() throws -> MaxClient {
        guard let urlString = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let url = URL(string: urlString),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        return MaxClient(
            baseURL: url, deviceToken: token, session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    func testGoalCrudAgainstRealMaxd() async throws {
        let client = try makeClient()

        let title = "MaxKit integration goal \(UUID().uuidString)"
        let created = try await client.createGoal(
            GoalSpec(title: title, category: "Learning", status: .tracking, progressNote: "")
        )
        // Removes the goal when an assertion stops the test before its own delete.
        addTeardownBlock { [client] in
            if try await client.listGoals().contains(where: { $0.id == created.id }) {
                try await client.deleteGoal(id: created.id)
            }
        }
        XCTAssertEqual(created.title, title)
        XCTAssertEqual(created.category, "Learning")
        XCTAssertEqual(created.status, .tracking)
        XCTAssertFalse(created.id.isEmpty)

        let listed = try await client.listGoals()
        XCTAssertTrue(listed.contains(created))

        let updated = try await client.updateGoal(
            id: created.id,
            GoalPatch(title: nil, category: nil, status: .done, progressNote: "finished")
        )
        XCTAssertEqual(updated.id, created.id)
        XCTAssertEqual(updated.status, .done)
        XCTAssertEqual(updated.progressNote, "finished")
        XCTAssertEqual(updated.title, title)

        // Schedules list against the same engine, for the shared client.
        _ = try await client.listSchedules()

        try await client.deleteGoal(id: created.id)
        let afterDelete = try await client.listGoals()
        XCTAssertFalse(afterDelete.contains { $0.id == created.id })
    }

    /// The session's edit and delete, on a goal that has no schedules.
    func testEditAndDeleteGoalWithNoSchedulesAgainstRealMaxd() async throws {
        let client = try makeClient()

        let created = try await client.createGoal(
            GoalSpec(
                title: "MaxKit edit goal \(UUID().uuidString)",
                category: "Learning",
                status: .tracking,
                progressNote: ""
            )
        )
        addTeardownBlock { [client] in
            if try await client.listGoals().contains(where: { $0.id == created.id }) {
                try await client.deleteGoal(id: created.id)
            }
        }

        let session = await MainActor.run { GoalsSession(client: client) }
        await session.load()
        let editedTitle = "MaxKit edited goal \(UUID().uuidString)"
        let edited = await session.edit(
            created, title: editedTitle, category: "Work", tracking: false
        )
        XCTAssertTrue(edited)
        let sessionGoals = await session.goals
        let sessionGoal = sessionGoals.first { $0.id == created.id }
        XCTAssertEqual(sessionGoal?.title, editedTitle)
        XCTAssertEqual(sessionGoal?.category, "Work")
        XCTAssertEqual(sessionGoal?.status, .active)

        let listed = try await client.listGoals()
        XCTAssertEqual(listed.first { $0.id == created.id }?.title, editedTitle)

        let deleted = await session.delete(created)
        XCTAssertTrue(deleted)
        let afterDelete = try await client.listGoals()
        XCTAssertFalse(afterDelete.contains { $0.id == created.id })
    }
}
