import XCTest

/// Mac Ideas and Feed flows against a real local maxd with the scripted
/// provider (task 104, E2E slice 5).
///
/// Guarded by `MAX_E2E_IDEAS=1`: the scripted turns in
/// `apps/uitests/fixtures/ideas.json` are consumed in order (a failing
/// refresh, then a batch of three ideas) and taking or hiding an idea
/// mutates the open ideas, so these tests need their own
/// fresh maxd instead of the shared chat-fixture one. `run-ui-tests.sh`
/// arranges that phase; without the flag every test here skips.
///
/// The fixture's batch is the minimum the engine accepts (three ideas):
/// one chat idea, one schedule idea and one chat idea to hide. Keep
/// the titles and whys below in step with the fixture.
final class MaxMacIdeasUITests: XCTestCase {

    /// Turkish labels, each the `tr` value of a shipped string; the
    /// English key is in the comment so a catalog rename is easy to trace.
    private enum Label {
        /// Sidebar ideas destination, "Ideas".
        static let ideas = "Fikirler"
        /// Sidebar feed destination, "Feed".
        static let feed = "Akış"
        /// Ideas toolbar text button, "New ideas".
        static let newIdeas = "Yeni fikirler"
        /// Idea row context menu item, "Hide".
        static let hide = "Gizle"
        /// Failure retry button, MaxKit "Try again".
        static let tryAgain = "Tekrar dene"
        /// Ideas empty state title, "No ideas yet".
        static let ideasEmpty = "Henüz fikir yok"
        /// Feed empty state title, "Nothing finished yet".
        static let feedEmpty = "Henüz biten iş yok"
        /// Feed empty state action, "Go to Schedules".
        static let goToSchedules = "Zamanlamalara git"
    }

    /// Fixture idea titles and the words the flows look for.
    private enum Fixture {
        static let chatTitle = "E2E sohbet fikri"
        static let scheduleTitle = "E2E zamanlama fikri"
        static let dismissedTitle = "E2E kapatılacak fikir"
        static let chatWhy = "Sohbet fikri kabul akışını sınar."
        /// What the chat idea would run if it were accepted; a tapped idea
        /// never sends, so this must not show up in the chat.
        static let chatPrompt = "E2E sohbet fikrini başlat"
        /// Turkish copy for the fixture's transient run error, not its raw diagnostic.
        static let refreshError = "Model sağlayıcın işi bitiremedi. Tekrar dene."
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The full Ideas flow in one test, because the scripted turns and
    /// the open-ideas state are sequential: a failing refresh shows the
    /// error state with Try again; the next refresh shows the batch;
    /// hiding one idea from its context menu survives an app relaunch;
    /// clicking the chat idea opens Chat with its title and why in the
    /// composer, unsent, and the idea leaves the list; clicking the
    /// schedule idea then adds its title on a new line under that draft.
    @MainActor
    func testIdeasRefreshHideAndCompose() throws {
        let dataDirectory = try requireIdeasPhase()
        var app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        E2EHarness.startNewChat(in: app)

        openSidebarDestination(Label.ideas, in: app)
        assertTextExists(Label.ideasEmpty, in: app)

        // Failure path first, while the list is still empty: only then
        // does the screen show the error state with Try again. Try again
        // reloads the list; a new generation run is "Yeni fikirler".
        activateButton(Label.newIdeas, in: app)
        assertTextExists(Fixture.refreshError, in: app)
        XCTAssertTrue(
            app.buttons[Label.tryAgain].waitForExistence(timeout: 15),
            "error state has no '\(Label.tryAgain)' button"
        )

        activateButton(Label.newIdeas, in: app)
        for title in [Fixture.chatTitle, Fixture.scheduleTitle, Fixture.dismissedTitle] {
            assertTextExists(title, in: app)
        }

        hideIdea(Fixture.dismissedTitle, in: app)
        assertTextGone(Fixture.dismissedTitle, in: app)

        // Relaunch against the same maxd: the dismissal was the engine's,
        // not just the row's, so the idea stays gone after a reload.
        app.terminate()
        app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear after relaunch"
        )
        E2EHarness.startNewChat(in: app)
        openSidebarDestination(Label.ideas, in: app)
        assertTextExists(Fixture.chatTitle, in: app)
        assertTextExists(Fixture.scheduleTitle, in: app)
        XCTAssertFalse(
            textElement(Fixture.dismissedTitle, in: app).exists,
            "dismissed idea '\(Fixture.dismissedTitle)' came back after relaunch"
        )

        assertTakingIdeasFillsTheComposer(in: app)
    }

    /// Clicking the chat idea puts its title and why in the composer and
    /// sends nothing; the idea leaves the list, and a second idea joins the
    /// draft on a new line.
    @MainActor
    private func assertTakingIdeasFillsTheComposer(in app: XCUIApplication) {
        // A click puts the idea in the composer and sends nothing.
        E2EHarness.activate(ideaRow(Fixture.chatTitle, in: app))
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "clicking the chat idea did not open Chat"
        )
        assertComposerContains(Fixture.chatTitle + "\n" + Fixture.chatWhy, in: app)
        XCTAssertFalse(
            textElement(Fixture.chatPrompt, in: app).exists,
            "the idea's prompt was sent instead of left in the composer"
        )

        // The taken idea is gone; a second idea joins the draft on a new line.
        openSidebarDestination(Label.ideas, in: app)
        assertTextGone(Fixture.chatTitle, in: app)
        E2EHarness.activate(ideaRow(Fixture.scheduleTitle, in: app))
        assertComposerContains(Fixture.chatWhy + "\n" + Fixture.scheduleTitle, in: app)
    }

    /// Feed empty state. A finished scheduled run cannot be seeded under
    /// the scripted provider (schedules cannot run on it, and the
    /// schedule model deliberately has no "scripted"), so this asserts
    /// the empty state only; see the PR description.
    @MainActor
    func testFeedShowsEmptyState() throws {
        let app = E2EHarness.launch(dataDirectory: try requireIdeasPhase())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        openSidebarDestination(Label.feed, in: app)
        assertTextExists(Label.feedEmpty, in: app)
        XCTAssertTrue(
            app.buttons[Label.goToSchedules].waitForExistence(timeout: 15),
            "Akış empty state '\(Label.goToSchedules)' did not appear"
        )
    }

    // MARK: - Helpers

    /// The data directory, or a skip outside the ideas phase.
    @MainActor
    private func requireIdeasPhase() throws -> String {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_IDEAS"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_IDEAS is not 1; no ideas-fixture maxd was arranged "
                + "(run-ui-tests.sh runs that phase; see apps/uitests/README.md)."
        )
        return try E2EHarness.requireDataDirectory()
    }

    /// Clicks a sidebar destination by its Turkish title, as in
    /// `MaxMacUITests`: the row surfaces as a cell wrapping a static text.
    @MainActor
    private func openSidebarDestination(_ title: String, in app: XCUIApplication) {
        let cell = app.cells
            .matching(NSPredicate(format: "label == %@", title))
            .firstMatch
        if cell.waitForExistence(timeout: 10) {
            E2EHarness.activate(cell)
            return
        }
        let text = app.staticTexts[title].firstMatch
        XCTAssertTrue(text.waitForExistence(timeout: 5), "sidebar row '\(title)' not found")
        E2EHarness.activate(text)
    }

    /// The first element whose label or value contains `text`. On macOS a
    /// plain SwiftUI `Text` exposes its string as the accessibility
    /// value, not the label, so both are matched. The value is matched only
    /// on text elements: radio buttons, checkboxes and segmented controls
    /// carry numeric values, and a substring test on those makes the whole
    /// query fail ("Failed to get matching snapshots").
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

    @MainActor
    private func activateButton(_ label: String, in app: XCUIApplication) {
        let button = app.buttons[label].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 15), "button '\(label)' not found")
        E2EHarness.activate(button)
    }

    /// The idea row titled `title`: one button labelled with the title and
    /// the why.
    @MainActor
    private func ideaRow(_ title: String, in app: XCUIApplication) -> XCUIElement {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "idea row '\(title)' not found")
        return row
    }

    /// Hides an idea through its row's context menu.
    @MainActor
    private func hideIdea(_ title: String, in app: XCUIApplication) {
        ideaRow(title, in: app).rightClick()
        let item = app.menuItems[Label.hide].firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "no '\(Label.hide)' menu item")
        item.click()
    }

    /// Waits until the composer's text contains `text`.
    @MainActor
    private func assertComposerContains(_ text: String, in app: XCUIApplication) {
        let deadline = Date().addingTimeInterval(15)
        while !E2EHarness.composerText(in: app).contains(text), Date() < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(0.25))
        }
        XCTAssertTrue(
            E2EHarness.composerText(in: app).contains(text),
            "composer does not contain '\(text)': '\(E2EHarness.composerText(in: app))'"
        )
    }

}
