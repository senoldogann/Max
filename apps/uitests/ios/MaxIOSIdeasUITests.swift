import XCTest

/// iOS Ideas and Feed flows against a real local maxd with the scripted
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
/// the titles and whys below in step with the fixture. Unlike Mac, an
/// iOS row offers "Gizle" on a long press instead of a right click.
final class MaxIOSIdeasUITests: XCTestCase {

    /// Turkish labels, each the `tr` value of a shipped string; the
    /// English key is in the comment so a catalog rename is easy to trace.
    private enum Label {
        /// Tab bar chat destination, "Chat".
        static let chat = "Ana sohbet"
        /// Tab bar ideas destination, "Ideas".
        static let ideas = "Fikirler"
        /// Tab bar feed destination, "Feed".
        static let feed = "Akış"
        /// Ideas header button, "New ideas".
        static let newIdeas = "Yeni fikirler"
        /// Failure retry button, "Try again".
        static let tryAgain = "Tekrar dene"
        /// Ideas empty state title, "No ideas yet".
        static let ideasEmpty = "Henüz fikir yok"
        /// Feed empty state title, "Nothing finished yet".
        static let feedEmpty = "Henüz biten iş yok"
        /// Idea row context menu item, "Hide".
        static let hide = "Gizle"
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
    /// the open-ideas state are sequential: a failing refresh shows its
    /// error line with Try again; the next refresh shows the batch;
    /// hiding one idea from its long-press menu stays hidden after leaving
    /// and returning (the screen reloads on appear); tapping the chat idea
    /// opens Ana sohbet with its title and why in the composer, unsent, and
    /// the idea leaves the list; tapping the schedule idea then adds its
    /// title on a new line under that draft.
    @MainActor
    func testIdeasRefreshHideAndCompose() throws {
        let app = E2EHarness.launch(dataDirectory: try requireIdeasPhase())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        E2EHarness.startNewChat(in: app)

        openTab(Label.ideas, in: app)
        assertTextExists(Label.ideasEmpty, in: app)

        // Failure path first, while the list is still empty: the failed
        // run shows as one line under the title with Try again, above the
        // empty state. Try again reloads the list; a new generation run is
        // "Yeni fikirler".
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

        // A long press offers "Gizle", which hides the idea.
        ideaRow(Fixture.dismissedTitle, in: app).press(forDuration: 1.0)
        activateButton(Label.hide, in: app)
        assertTextGone(Fixture.dismissedTitle, in: app)

        openTab(Label.chat, in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with Ana sohbet"
        )
        openTab(Label.ideas, in: app)
        assertTextExists(Fixture.chatTitle, in: app)
        assertTextExists(Fixture.scheduleTitle, in: app)
        XCTAssertFalse(
            textElement(Fixture.dismissedTitle, in: app).exists,
            "dismissed idea '\(Fixture.dismissedTitle)' came back after reload"
        )

        assertTakingIdeasFillsTheComposer(in: app)
    }

    /// Tapping the chat idea puts its title and why in the composer and
    /// sends nothing; the idea leaves the list, and a second idea joins the
    /// draft on a new line.
    @MainActor
    private func assertTakingIdeasFillsTheComposer(in app: XCUIApplication) {
        // A tap puts the idea in the composer and sends nothing.
        E2EHarness.activate(ideaRow(Fixture.chatTitle, in: app))
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "tapping the chat idea did not open Ana sohbet"
        )
        assertComposerContains(Fixture.chatTitle + "\n" + Fixture.chatWhy, in: app)
        XCTAssertFalse(
            textElement(Fixture.chatPrompt, in: app).exists,
            "the idea's prompt was sent instead of left in the composer"
        )

        // The taken idea is gone; a second idea joins the draft on a new line.
        openTab(Label.ideas, in: app)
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
        openTab(Label.feed, in: app)
        assertTextExists(Label.feedEmpty, in: app)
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

    /// Taps a tab by its Turkish title. The tabs are icon-only with the
    /// title kept as the accessibility label.
    @MainActor
    private func openTab(_ title: String, in app: XCUIApplication) {
        let tab = app.tabBars.buttons[title].firstMatch
        if tab.waitForExistence(timeout: 10) {
            E2EHarness.activate(tab)
            return
        }
        let button = app.buttons[title].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 5), "tab '\(title)' not found")
        E2EHarness.activate(button)
    }

    /// The first element whose label or value contains `text`.
    @MainActor
    private func textElement(_ text: String, in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(
            format: "label CONTAINS %@ OR value CONTAINS %@", text, text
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

    /// The idea row titled `title`: one button labelled with the title and
    /// the why.
    @MainActor
    private func ideaRow(_ title: String, in app: XCUIApplication) -> XCUIElement {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "idea row '\(title)' not found")
        return row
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

    @MainActor
    private func activateButton(_ label: String, in app: XCUIApplication) {
        let button = app.buttons[label].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 15), "button '\(label)' not found")
        E2EHarness.activate(button)
    }

}
