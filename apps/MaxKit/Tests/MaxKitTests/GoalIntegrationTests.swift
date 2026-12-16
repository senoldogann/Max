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

    func testSessionCreatesSubgoalAndReopensTrackingGoalAgainstRealMaxd() async throws {
        let client = try makeClient()
        let title = "MaxKit hierarchy \(UUID().uuidString)"
        let session = await MainActor.run { GoalsSession(client: client) }
        await session.load()
        let supported = await session.supportsHierarchy
        try XCTSkipUnless(supported, "engine does not advertise goal hierarchy")
        let parent = try await client.createGoal(
            GoalSpec(title: title, category: "Learning", status: .tracking, progressNote: "")
        )
        addTeardownBlock { [client] in
            let goals = try await client.listGoals()
            for child in goals where child.parentID == parent.id || child.title == title + " child" {
                try await client.deleteGoal(id: child.id)
            }
            try await client.deleteGoal(id: parent.id)
        }
        let created = await session.create(
            title: title + " child", category: "Learning", tracking: true, parentID: parent.id
        )
        XCTAssertTrue(created)
        await session.load()
        let rows = await session.goals
        let child = try XCTUnwrap(rows.first { $0.parentID == parent.id })
        await session.toggle(child)
        let done = try await client.listGoals().first { $0.id == child.id }
        XCTAssertEqual(done?.status, .done)
        XCTAssertEqual(done?.previousStatus, .tracking)
        let reopenedSession = await MainActor.run { GoalsSession(client: client) }
        await reopenedSession.load()
        await reopenedSession.toggle(child)
        let reopened = try await client.listGoals().first { $0.id == child.id }
        XCTAssertEqual(reopened?.status, .tracking)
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

    /// Found by dot's audit of main d7a237a5 (task 741): a rename from a sheet
    /// opened before another device completed the goal reopened it.
    func testStaleRenameKeepsANewerCompletionAgainstRealMaxd() async throws {
        let client = try makeClient()
        let opened = try await client.createGoal(
            GoalSpec(title: "MaxKit stale \(UUID().uuidString)", category: "Work", status: .active, progressNote: "")
        )
        addTeardownBlock { [client] in try await client.deleteGoal(id: opened.id) }
        let session = await MainActor.run { GoalsSession(client: client) }
        await session.load()
        _ = try await client.updateGoal(
            id: opened.id, GoalPatch(title: nil, category: nil, status: .done, progressNote: nil)
        )
        let saved = await session.edit(opened, title: opened.title + " renamed", category: "Work", tracking: false)
        XCTAssertTrue(saved)
        let stored = try await client.listGoals().first { $0.id == opened.id }
        XCTAssertEqual(stored?.status, .done)
        XCTAssertEqual(stored?.title, opened.title + " renamed")
    }
}
