import Foundation
import XCTest
@testable import MaxKit

/// Goal and schedule decoding against responses copied from a real maxd
/// (the app's own FastAPI app with its SQLite store, via TestClient), plus
/// the pure `goalSections` grouping.
final class GoalTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, from json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    // MARK: - Decoding real maxd responses

    func testGoalDecodesFromRealMaxd() throws {
        let goal = try decode(
            Goal.self,
            from: #"{"category":"Learning","created_at":"2026-12-10T03:30:15.415047Z","id":"aa66ededbfd14e8d8b955c1c7f5101fe","progress_note":"From 42 messages","status":"active","title":"Learn the owner's writing style"}"#
        )
        XCTAssertEqual(goal.id, "aa66ededbfd14e8d8b955c1c7f5101fe")
        XCTAssertEqual(goal.title, "Learn the owner's writing style")
        XCTAssertEqual(goal.category, "Learning")
        XCTAssertEqual(goal.status, .active)
        XCTAssertEqual(goal.progressNote, "From 42 messages")
        XCTAssertEqual(goal.createdAt, "2026-12-10T03:30:15.415047Z")
    }

    func testGoalListDecodesFromRealMaxd() throws {
        let goals = try decode(
            [Goal].self,
            from: #"[{"category":"Work","created_at":"2026-12-10T03:30:15.427577Z","id":"a85ae64bf01e4a9db1edb0cef982aa97","progress_note":"Fridays at 17:00","status":"done","title":"Set up the weekly review"},{"category":"Work","created_at":"2026-12-10T03:30:15.422988Z","id":"b7e2080c7bce438889619b31c588824b","progress_note":"Checking every hour","status":"tracking","title":"Keep the inbox under 20 unread"},{"category":"Learning","created_at":"2026-12-10T03:30:15.415047Z","id":"aa66ededbfd14e8d8b955c1c7f5101fe","progress_note":"From 42 messages","status":"active","title":"Learn the owner's writing style"}]"#
        )
        XCTAssertEqual(goals.count, 3)
        XCTAssertEqual(goals.map(\.status), [.done, .tracking, .active])
    }

    func testCronScheduleDecodesFromRealMaxd() throws {
        let schedule = try decode(
            Schedule.self,
            from: #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.434407Z","cron":"0 9 * * 1-5","enabled":true,"goal_id":"b7e2080c7bce438889619b31c588824b","id":"0dbfd7266bc042a5a959b0827d675ad4","kind":"cron","last_slot":null,"needs_desktop":false,"prompt":"Check the inbox","provider":"claude-subscription","run_at":null,"timezone":"Europe/Istanbul"}"#
        )
        XCTAssertEqual(schedule.id, "0dbfd7266bc042a5a959b0827d675ad4")
        XCTAssertEqual(schedule.goalID, "b7e2080c7bce438889619b31c588824b")
        XCTAssertEqual(schedule.prompt, "Check the inbox")
        XCTAssertEqual(schedule.kind, .cron)
        XCTAssertEqual(schedule.cron, "0 9 * * 1-5")
        XCTAssertNil(schedule.runAt)
        XCTAssertEqual(schedule.timezone, "Europe/Istanbul")
        XCTAssertFalse(schedule.needsDesktop)
        XCTAssertEqual(schedule.approvalMode, .askRisky)
        XCTAssertEqual(schedule.provider, .claudeSubscription)
        XCTAssertTrue(schedule.enabled)
        XCTAssertNil(schedule.lastSlot)
    }

    func testOnceScheduleDecodesFromRealMaxd() throws {
        let schedule = try decode(
            Schedule.self,
            from: #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.438988Z","cron":null,"enabled":true,"goal_id":null,"id":"901cea2873124360866bd3a081619945","kind":"once","last_slot":null,"needs_desktop":false,"prompt":"Plan the week","provider":"claude-subscription","run_at":"2026-12-31T10:00:00Z","timezone":"Europe/Istanbul"}"#
        )
        XCTAssertEqual(schedule.kind, .once)
        XCTAssertNil(schedule.cron)
        XCTAssertNil(schedule.goalID)
        // maxd stores one-off times in UTC: +02:00 became Z.
        XCTAssertEqual(schedule.runAt, "2026-12-31T10:00:00Z")
    }

    /// Task 326: a schedule the agent created says so; an older engine
    /// sends no `created_by`, and the row reads as the owner's.
    func testAgentCreatedScheduleIsMarked() throws {
        let agent = try decode(
            Schedule.self,
            from: #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.438988Z","created_by":"agent","cron":null,"enabled":true,"goal_id":null,"id":"901cea2873124360866bd3a081619945","kind":"once","last_slot":null,"needs_desktop":false,"prompt":"Call the dentist","provider":"claude-subscription","run_at":"2026-12-31T10:00:00Z","source_conversation_id":"c1","timezone":"Europe/Istanbul"}"#
        )
        XCTAssertTrue(agent.createdByMax)
        let older = try decode(
            Schedule.self,
            from: #"{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.438988Z","cron":null,"enabled":true,"goal_id":null,"id":"901cea2873124360866bd3a081619945","kind":"once","last_slot":null,"needs_desktop":false,"prompt":"Plan the week","provider":"claude-subscription","run_at":"2026-12-31T10:00:00Z","timezone":"Europe/Istanbul"}"#
        )
        XCTAssertFalse(older.createdByMax)
        XCTAssertNil(older.createdBy)
    }

    func testScheduleListDecodesFromRealMaxd() throws {
        let schedules = try decode(
            [Schedule].self,
            from: #"[{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.438988Z","cron":null,"enabled":true,"goal_id":null,"id":"901cea2873124360866bd3a081619945","kind":"once","last_slot":null,"needs_desktop":false,"prompt":"Plan the week","provider":"claude-subscription","run_at":"2026-12-31T10:00:00Z","timezone":"Europe/Istanbul"},{"approval_mode":"ask_risky","created_at":"2026-12-10T03:30:15.434407Z","cron":"0 9 * * 1-5","enabled":true,"goal_id":"b7e2080c7bce438889619b31c588824b","id":"0dbfd7266bc042a5a959b0827d675ad4","kind":"cron","last_slot":null,"needs_desktop":false,"prompt":"Check the inbox","provider":"claude-subscription","run_at":null,"timezone":"Europe/Istanbul"}]"#
        )
        XCTAssertEqual(schedules.count, 2)
        XCTAssertEqual(schedules.map(\.kind), [.once, .cron])
    }

    func testSchedulerHoldDecodesFromRealMaxd() throws {
        let unset = try decode(
            SchedulerHold.self, from: #"{"paused":false,"updated_at":null}"#
        )
        XCTAssertEqual(unset, SchedulerHold(paused: false, updatedAt: nil))
        let held = try decode(
            SchedulerHold.self,
            from: #"{"paused":true,"updated_at":"2026-12-13T09:00:00Z"}"#
        )
        XCTAssertEqual(held, SchedulerHold(paused: true, updatedAt: "2026-12-13T09:00:00Z"))
    }

    // MARK: - Encoding requests

    func testGoalSpecEncodesSnakeCase() throws {
        let data = try JSONEncoder().encode(
            GoalSpec(title: "Plan week", category: "Life", status: .tracking, progressNote: "")
        )
        let object = try JSONSerialization.jsonObject(with: data) as? [String: String]
        XCTAssertEqual(
            object,
            ["title": "Plan week", "category": "Life", "status": "tracking", "progress_note": ""]
        )
    }

    func testGoalPatchSendsOnlySetFields() throws {
        let data = try JSONEncoder().encode(GoalPatch(title: nil, category: nil, status: .done, progressNote: nil))
        let object = try JSONSerialization.jsonObject(with: data) as? [String: String]
        XCTAssertEqual(object, ["status": "done"])
    }

    func testGoalPatchWithNoteSendsOnlyNote() throws {
        let data = try JSONEncoder().encode(GoalPatch(title: nil, category: nil, status: nil, progressNote: "Booked"))
        let object = try JSONSerialization.jsonObject(with: data) as? [String: String]
        XCTAssertEqual(object, ["progress_note": "Booked"])
    }

    // MARK: - Sections

    private func goal(_ title: String, _ status: GoalStatus) -> Goal {
        Goal(
            id: title, title: title, category: "Work", status: status,
            progressNote: "", createdAt: "2026-12-10T03:30:15Z"
        )
    }

    func testSectionsSplitTrackingActiveAndDone() {
        let sections = goalSections([
            goal("active-a", .active),
            goal("done-a", .done),
            goal("tracking-a", .tracking),
            goal("active-b", .active),
            goal("done-b", .done),
            goal("tracking-b", .tracking),
        ])
        XCTAssertEqual(
            sections.map(\.title),
            [
                String(localized: "Tracking", table: "Goals", bundle: .module),
                String(localized: "Goals", table: "Shared", bundle: .module),
                String(localized: "Completed", table: "Goals", bundle: .module),
            ]
        )
        XCTAssertEqual(sections.map(\.kind), [.tracking, .goals, .done])
        XCTAssertEqual(sections[0].dot, .statusGreen)
        XCTAssertEqual(sections[0].goals.map(\.title), ["tracking-a", "tracking-b"])
        XCTAssertEqual(sections[1].dot, .statusBlue)
        XCTAssertEqual(sections[1].goals.map(\.title), ["active-a", "active-b"])
        XCTAssertNil(sections[2].dot)
        XCTAssertEqual(sections[2].goals.map(\.title), ["done-a", "done-b"])
    }

    func testSubgoalsStayWithParentInPreorderEvenWithMixedStatuses() throws {
        var parent = goal("parent", .done)
        parent.previousStatus = .tracking
        var child = goal("child", .active)
        child.parentID = parent.id
        var grandchild = goal("grandchild", .done)
        grandchild.parentID = child.id
        var orphan = goal("orphan", .active)
        orphan.parentID = "missing"
        let sections = goalSections([orphan, grandchild, child, parent])
        let tracking = try XCTUnwrap(sections.first)
        XCTAssertEqual(tracking.kind, .tracking)
        XCTAssertEqual(tracking.goals.map(\.id), ["parent", "child", "grandchild"])
        XCTAssertEqual(tracking.depths, ["parent": 0, "child": 1, "grandchild": 2])
        XCTAssertEqual(sections.last?.goals.map(\.id), ["orphan"])
    }

    func testCycleFromAStoredProjectionStillShowsEachGoalOnce() {
        var first = goal("first", .active)
        var second = goal("second", .active)
        first.parentID = second.id
        second.parentID = first.id
        XCTAssertEqual(goalSections([first, second]).last?.goals.map(\.id), ["first", "second"])
    }

    func testCompletionUsesKnownPreviousStatusAndLegacyFallback() {
        var tracked = goal("plan", .tracking)
        XCTAssertEqual(goalToggleStatus(tracked), .done)
        tracked.status = .done
        XCTAssertEqual(goalToggleStatus(tracked), .active)
        tracked.previousStatus = .tracking
        XCTAssertEqual(goalToggleStatus(tracked), .tracking)
        tracked.previousStatus = .active
        XCTAssertEqual(goalToggleStatus(tracked), .active)
    }

    func testDiscussTextContainsGoalAndProgress() {
        var plan = goal("Unique goal title", .tracking)
        plan.progressNote = "My current progress"
        let draft = goalDiscussionDraft(plan)
        XCTAssertTrue(draft.contains(plan.title))
        XCTAssertTrue(draft.contains(plan.progressNote))
    }

    func testSubgoalWireFieldsRequireCapabilityAndCanDetach() throws {
        let version = try decode(VersionOut.self, from: #"{"api_version":3,"engine_version":"0.1"}"#)
        XCTAssertNotEqual(version.goalHierarchy, true)
        XCTAssertNil(goalCreateSpec(title: "Child", category: "Work", tracking: true,
                                    parentID: "parent", supportsHierarchy: false))
        let spec = try XCTUnwrap(goalCreateSpec(
            title: "Child", category: "Work", tracking: true,
            parentID: "parent", supportsHierarchy: true
        ))
        let data = try JSONEncoder().encode(spec)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: String])
        XCTAssertEqual(object["parent_id"], "parent")
        let detached = try JSONEncoder().encode(GoalPatch(
            title: nil, category: nil, status: nil, progressNote: nil, detachFromParent: true
        ))
        let detachObject = try XCTUnwrap(JSONSerialization.jsonObject(with: detached) as? [String: Any])
        XCTAssertTrue(detachObject["parent_id"] is NSNull)
    }

    // MARK: - Editing

    func testEditedGoalStatusFollowsTheTrackingToggle() {
        XCTAssertEqual(editedGoalStatus(current: .active, tracking: true), .tracking)
        XCTAssertEqual(editedGoalStatus(current: .done, tracking: true), .tracking)
        XCTAssertEqual(editedGoalStatus(current: .tracking, tracking: true), .tracking)
        XCTAssertEqual(editedGoalStatus(current: .tracking, tracking: false), .active)
        XCTAssertEqual(editedGoalStatus(current: .active, tracking: false), .active)
        // Editing a done goal without turning tracking on keeps it done.
        XCTAssertEqual(editedGoalStatus(current: .done, tracking: false), .done)
    }

    /// Found by dot's audit of main d7a237a5 (task 741): the edit sheet sent
    /// title, category and status from the goal it opened with, so an iPhone
    /// rename undid a newer completion made on the Mac.
    func testEditSendsOnlyChangedFieldsAndKeepsANewerCompletion() {
        let opened = goal("Ship", .active)
        var completed = opened
        completed.status = .done
        let renamed = goalEditOutcome(
            opened: opened, current: completed, title: "Ship it", category: "Work", tracking: false
        )
        XCTAssertEqual(renamed, .patch(GoalPatch(title: "Ship it", category: nil, status: nil, progressNote: nil)))
        XCTAssertEqual(
            goalEditOutcome(opened: opened, current: completed, title: "Ship", category: "Work", tracking: false),
            .unchanged
        )
        XCTAssertEqual(
            goalEditOutcome(opened: opened, current: opened, title: "Ship", category: "Learning", tracking: true),
            .patch(GoalPatch(title: nil, category: "Learning", status: .tracking, progressNote: nil))
        )
    }

    /// Found by dot's audit of main d7a237a5 (task 741): a field changed on
    /// both devices to different values is a conflict, not a silent overwrite.
    func testEditOfAFieldChangedElsewhereIsAConflict() {
        let opened = goal("Ship", .active)
        var renamedElsewhere = opened
        renamedElsewhere.title = "Ship v2"
        XCTAssertEqual(
            goalEditOutcome(opened: opened, current: renamedElsewhere, title: "Ship it", category: "Work", tracking: false),
            .conflict
        )
        XCTAssertEqual(
            goalEditOutcome(opened: opened, current: renamedElsewhere, title: "Ship v2", category: "Work", tracking: false),
            .unchanged
        )
        var completed = opened
        completed.status = .done
        XCTAssertEqual(
            goalEditOutcome(opened: opened, current: completed, title: "Ship", category: "Work", tracking: true),
            .conflict
        )
    }

    func testSectionsKeepEmptyTrackingAndOmitEmptyGoalsAndDone() {
        // Tracking stays, empty, so the screen says no goal is tracked yet.
        let empty = goalSections([])
        XCTAssertEqual(empty.map(\.title), [String(localized: "Tracking", table: "Goals", bundle: .module)])
        XCTAssertEqual(empty[0].goals, [])
        XCTAssertEqual(
            goalSections([goal("only-tracking", .tracking)]).map(\.title),
            [String(localized: "Tracking", table: "Goals", bundle: .module)]
        )
        XCTAssertEqual(
            goalSections([goal("only-active", .active)]).map(\.title),
            [String(localized: "Tracking", table: "Goals", bundle: .module), String(localized: "Goals", table: "Shared", bundle: .module)]
        )
        XCTAssertEqual(
            goalSections([goal("only-done", .done)]).map(\.title),
            [String(localized: "Tracking", table: "Goals", bundle: .module), String(localized: "Completed", table: "Goals", bundle: .module)]
        )
    }

    /// The section titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testSectionTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Tracking", table: "Goals"), "Tracking")
        XCTAssertEqual(englishString("Goals", table: "Shared"), "Goals")
        XCTAssertEqual(englishString("Done", table: "Shared"), "Done")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
