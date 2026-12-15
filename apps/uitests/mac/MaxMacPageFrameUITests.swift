import XCTest

/// The Mac page frame (`docs/mac-design.md` step 5) on the Goals and
/// Schedules pages, against a real local maxd with the scripted
/// provider: the frame's title and ellipsis menu, toggling a goal, and
/// creating a schedule from the title row's plus. Identifiers and the
/// rows' own words only, never localized copy. Each test creates its
/// own uniquely titled row and deletes it again, so the shared fixture
/// maxd is left as it was found.
final class MaxMacPageFrameUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Goals in the frame: create a goal from a category row, toggle its
    /// checkbox, and it leaves the tracking list for the collapsed
    /// Completed section; expanding that section shows it again.
    @MainActor
    func testGoalToggleInPageFrame() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        E2EHarness.openRailDestination("goals", in: app)
        assertPageFrame("goals-page", refresh: "goals-page-refresh", in: app)

        let title = "E2E sayfa hedefi \(UUID().uuidString.prefix(8))"
        let category = app.buttons["goal-category-Health"].firstMatch
        XCTAssertTrue(category.waitForExistence(timeout: 15), "no Health category row")
        reveal(category, in: app)
        E2EHarness.activate(category)

        let field = app.textFields["goal-editor-title"].firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10), "goal editor did not open")
        E2EHarness.activate(field)
        field.typeText(title)
        let save = app.buttons["goal-editor-save"].firstMatch
        XCTAssertTrue(save.waitForExistence(timeout: 10), "goal editor has no save button")
        E2EHarness.activate(save)
        assertTextExists(title, in: app)

        // Toggling the checkbox completes the goal: its row leaves the
        // list and the Completed section's toggle stands in its place.
        let checkbox = button(identifierPrefix: "goal-checkbox-", labelContaining: title, in: app)
        XCTAssertTrue(checkbox.waitForExistence(timeout: 10), "goal checkbox not found")
        reveal(checkbox, in: app)
        E2EHarness.activate(checkbox)
        assertTextGone(title, in: app)

        let completed = app.buttons["goals-completed-toggle"].firstMatch
        XCTAssertTrue(completed.waitForExistence(timeout: 10), "no Completed section")
        reveal(completed, in: app)
        E2EHarness.activate(completed)
        assertTextExists(title, in: app)

        deleteGoal(title, in: app)
    }

    /// Schedules in the frame: the plus in the title row opens the
    /// create sheet, and saving it puts the new schedule's row in the
    /// list.
    @MainActor
    func testScheduleCreateInPageFrame() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        E2EHarness.openRailDestination("schedules", in: app)
        assertPageFrame("schedules-page", refresh: "schedules-page-refresh", in: app)

        let create = app.buttons["schedules-create"].firstMatch
        XCTAssertTrue(create.waitForExistence(timeout: 15), "no create plus in the title row")
        E2EHarness.activate(create)

        let prompt = "E2E sayfa zamanlaması \(UUID().uuidString.prefix(8))"
        let field = E2EHarness.element("schedule-editor-prompt", in: app)
        XCTAssertTrue(field.waitForExistence(timeout: 10), "schedule editor did not open")
        E2EHarness.activate(field)
        field.typeText(prompt)
        let save = app.buttons["schedule-editor-save"].firstMatch
        XCTAssertTrue(save.waitForExistence(timeout: 10), "schedule editor has no create button")
        E2EHarness.activate(save)
        assertTextExists(prompt, in: app)

        deleteSchedule(prompt, in: app)
    }

    // MARK: - Helpers

    /// The frame is up: its title, its ellipsis button with a label, and
    /// the Refresh action inside the ellipsis menu.
    @MainActor
    private func assertPageFrame(_ page: String, refresh: String, in app: XCUIApplication) {
        E2EHarness.assertExists("\(page)-title", in: app)
        let menu = app.buttons["\(page)-menu"].firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 10), "no ellipsis button for \(page)")
        XCTAssertFalse(menu.label.isEmpty, "the ellipsis button has no VoiceOver label")
        E2EHarness.activate(menu)
        let item = app.menuItems[refresh].firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "no Refresh in the \(page) menu")
        app.typeKey(.escape, modifierFlags: [])
    }

    /// Deletes the goal through its row menu and the confirmation, so
    /// the shared fixture keeps no row from this test.
    @MainActor
    private func deleteGoal(_ title: String, in app: XCUIApplication) {
        let options = button(identifierPrefix: "goal-options-", labelContaining: title, in: app)
        XCTAssertTrue(options.waitForExistence(timeout: 10), "goal options not found")
        reveal(options, in: app)
        E2EHarness.activate(options)
        confirmDelete(menuItem: "goal-delete", confirm: "goal-delete-confirm", in: app)
        assertTextGone(title, in: app)
    }

    /// Deletes the schedule through its row menu and the confirmation.
    @MainActor
    private func deleteSchedule(_ prompt: String, in app: XCUIApplication) {
        let options = button(
            identifierPrefix: "schedule-options-", labelContaining: prompt, in: app
        )
        XCTAssertTrue(options.waitForExistence(timeout: 10), "schedule options not found")
        reveal(options, in: app)
        E2EHarness.activate(options)
        confirmDelete(menuItem: "schedule-delete", confirm: "schedule-delete-confirm", in: app)
        assertTextGone(prompt, in: app)
    }

    @MainActor
    private func confirmDelete(menuItem: String, confirm: String, in app: XCUIApplication) {
        let item = app.menuItems[menuItem].firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "no '\(menuItem)' menu item")
        item.click()
        let button = app.buttons[confirm].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 10), "no '\(confirm)' confirmation")
        E2EHarness.activate(button)
    }

    /// The first button whose identifier starts with `identifierPrefix`
    /// and whose label names `text` (a row control's label carries its
    /// row's title in every language).
    @MainActor
    private func button(
        identifierPrefix: String, labelContaining text: String, in app: XCUIApplication
    ) -> XCUIElement {
        let predicate = NSPredicate(
            format: "identifier BEGINSWITH %@ AND label CONTAINS %@",
            identifierPrefix, text
        )
        return app.buttons.matching(predicate).firstMatch
    }

    /// Scrolls the page until `element` can be clicked, for rows below
    /// the fold of the fixture window.
    @MainActor
    private func reveal(_ element: XCUIElement, in app: XCUIApplication) {
        for _ in 0..<6 where !element.isHittable {
            app.scrollViews.firstMatch
                .coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
                .scroll(byDeltaX: 0, deltaY: -300)
        }
    }

    /// The first element whose label or value contains `text`; on macOS
    /// a plain SwiftUI `Text` exposes its string as the value.
    @MainActor
    private func textElement(_ text: String, in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(
            format: "label CONTAINS %@ OR ((elementType == %d OR elementType == %d OR elementType == %d) AND value CONTAINS %@)",
            text,
            Int(XCUIElement.ElementType.staticText.rawValue),
            Int(XCUIElement.ElementType.textField.rawValue),
            Int(XCUIElement.ElementType.textView.rawValue),
            text
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    @MainActor
    private func assertTextExists(_ text: String, in app: XCUIApplication) {
        XCTAssertTrue(
            textElement(text, in: app).waitForExistence(timeout: 20),
            "'\(text)' did not appear. Accessibility tree:\n" + app.debugDescription
        )
    }

    @MainActor
    private func assertTextGone(_ text: String, in app: XCUIApplication) {
        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"),
            object: textElement(text, in: app)
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [gone], timeout: 15), .completed,
            "'\(text)' is still shown"
        )
    }
}
