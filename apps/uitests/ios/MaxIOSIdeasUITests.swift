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
/// iOS row offers "Hide" on a long press instead of a right click.
final class MaxIOSIdeasUITests: XCTestCase {

    /// Identifiers of the controls these flows use (`IdeasScreen`,
    /// `FeedScreen`); the destinations go by `Destination` raw value.
    private enum ID {
        static let chat = "chat"
        static let ideas = "ideas"
        static let feed = "feed"
        /// Ideas header button, "New ideas".
        static let newIdeas = "ideas-new"
        /// Ideas empty state, "No ideas yet".
        static let ideasEmpty = "ideas-empty"
        /// Feed empty state, "Nothing finished yet".
        static let feedEmpty = "feed-empty"
        /// Idea row context menu item, "Hide".
        static let hide = "idea-hide"
    }

    /// Fixture idea titles and the words the flows look for.
    private enum Fixture {
        static let chatTitle = "E2E sohbet fikri"
        static let chatEmoji = "👩🏽‍💻"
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
    /// the open-ideas state are sequential: the only idea a fresh maxd
    /// offers is the built-in starter, and hiding it empties the list
    /// (CI run 48937101004 found the test expecting an empty list while
    /// the starter was shown); a failing refresh shows its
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

        openTab(ID.ideas, in: app)
        // A fresh maxd offers only the built-in starter; hiding it, as the
        // owner would, empties the list.
        E2EHarness.onlyStarterIdea(in: app).press(forDuration: 1.0)
        activateButton(ID.hide, in: app)
        E2EHarness.assertExists(ID.ideasEmpty, in: app)

        // Failure path first, while the list is still empty: the failed
        // run shows as one line under the title with Try again, above the
        // empty state. Try again reloads the list; a new generation run is
        // "New ideas".
        activateButton(ID.newIdeas, in: app)
        E2EHarness.assertInlineError(Fixture.refreshError, in: app)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.inlineErrorAction].waitForExistence(timeout: 15),
            "the refresh error has no Try again button"
        )

        activateButton(ID.newIdeas, in: app)
        for title in [Fixture.chatTitle, Fixture.scheduleTitle, Fixture.dismissedTitle] {
            assertTextExists(title, in: app)
        }
        E2EHarness.assertIdeaGlyphs(in: app)

        // A long press offers "Hide", which hides the idea.
        E2EHarness.ideaRow(Fixture.dismissedTitle, in: app).press(forDuration: 1.0)
        activateButton(ID.hide, in: app)
        assertTextGone(Fixture.dismissedTitle, in: app)

        openTab(ID.chat, in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with the chat"
        )
        openTab(ID.ideas, in: app)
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
        E2EHarness.activate(E2EHarness.ideaRow(Fixture.chatTitle, in: app))
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "tapping the chat idea did not open the chat"
        )
        assertComposerContains(Fixture.chatTitle + "\n" + Fixture.chatWhy, in: app)
        XCTAssertFalse(E2EHarness.composerText(in: app).contains(Fixture.chatEmoji))
        XCTAssertFalse(
            textElement(Fixture.chatPrompt, in: app).exists,
            "the idea's prompt was sent instead of left in the composer"
        )

        // The taken idea is gone; a second idea joins the draft on a new line.
        openTab(ID.ideas, in: app)
        assertTextGone(Fixture.chatTitle, in: app)
        E2EHarness.activate(E2EHarness.ideaRow(Fixture.scheduleTitle, in: app))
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
        openTab(ID.feed, in: app)
        E2EHarness.assertExists(ID.feedEmpty, in: app)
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

    /// Opens a destination by its `Destination` raw value through the
    /// drawer's row for it: the tab bar's buttons take no identifier.
    @MainActor
    private func openTab(_ destination: String, in app: XCUIApplication) {
        E2EHarness.openDrawer(in: app)
        let row = app.buttons[E2EHarness.ID.drawerTab(destination)].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "the drawer has no '\(destination)' row. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(row)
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
    private func activateButton(_ identifier: String, in app: XCUIApplication) {
        let button = app.buttons[identifier].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 15), "button '\(identifier)' not found")
        E2EHarness.activate(button)
    }

}
