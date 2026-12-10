import XCTest

/// iOS Ideas and Feed flows against a real local maxd with the scripted
/// provider (task 104, E2E slice 5).
///
/// Guarded by `MAX_E2E_IDEAS=1`: the scripted turns in
/// `apps/uitests/fixtures/ideas.json` are consumed in order (a failing
/// refresh, a batch of three ideas, the accepted chat idea's reply) and
/// accept/dismiss mutate the open ideas, so these tests need their own
/// fresh maxd instead of the shared chat-fixture one. `run-ui-tests.sh`
/// arranges that phase; without the flag every test here skips.
///
/// The fixture's batch is the minimum the engine accepts (three ideas):
/// one chat idea, one schedule idea and one chat idea to dismiss. Keep
/// the titles, prompts and reply below in step with the fixture. Unlike
/// Mac, the iOS row buttons are labelled per idea ("Yap: <title>"), and
/// Schedules lives in the profile sheet.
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
        /// Ideas empty state, "Max suggests work here from your goals.".
        static let ideasEmpty = "Max hedeflerine göre burada iş önerir."
        /// Feed empty state, "Finished scheduled work shows up here.".
        static let feedEmpty = "Biten zamanlanmış işler burada görünür."
        /// Profile sheet close button, "Close the profile".
        static let closeProfile = "Profili kapat"
        /// Chrome button opening the profile sheet, "Open the profile".
        static let openProfile = "Profili aç"
        /// Profile segment, "Schedules".
        static let schedules = "Zamanlamalar"
        /// Schedules create row, MaxKit "Create a schedule".
        static let createSchedule = "Zamanlama oluştur"
    }

    /// Fixture idea titles and the words the flows look for.
    private enum Fixture {
        static let chatTitle = "E2E sohbet fikri"
        static let scheduleTitle = "E2E zamanlama fikri"
        static let dismissedTitle = "E2E kapatılacak fikir"
        static let schedulePrompt = "E2E zamanlanmış işi yap"
        /// The engine's 503 detail when a schedule idea is accepted under
        /// the scripted provider, shown verbatim in the failure caption.
        static let scheduleError = "The scripted test provider cannot run schedules."
        static let chatPrompt = "E2E sohbet fikrini başlat"
        static let chatReply = "E2E yanıtı: fikir sohbeti açıldı."
        /// The engine's generic run-error message: a failed generation
        /// run surfaces this, not the fixture's error text.
        static let refreshError = "The provider could not complete this job."
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The full Ideas flow in one test, because the scripted turns and
    /// the open-ideas state are sequential: a failing refresh shows the
    /// error state with Try again; the next refresh shows the batch;
    /// dismissing one idea stays dismissed after leaving and returning
    /// (the screen reloads on appear); accepting the schedule idea
    /// fails under the scripted provider (503, no mapping to a real
    /// provider), the error shows, the idea stays listed and Schedules
    /// in the profile sheet stays empty; accepting the chat idea opens
    /// Chat on the new conversation. The schedule-accept success path
    /// (saved paused, disabled, ask_risky) is covered by the engine
    /// integration test
    /// `test_accept_dispatches_once_with_safe_permissions`.
    @MainActor
    func testIdeasRefreshDismissAndAccept() throws {
        let app = E2EHarness.launch(dataDirectory: try requireIdeasPhase())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        openTab(Label.ideas, in: app)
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

        // Row buttons are labelled "Kapat: <title>" / "Yap: <title>".
        activateButton("Kapat: \(Fixture.dismissedTitle)", in: app)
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

        // Schedule accept is a failure path here: the scripted provider
        // cannot run schedules, so maxd answers 503 and the app shows
        // that error; the idea stays listed and no schedule is created.
        activateButton("Yap: \(Fixture.scheduleTitle)", in: app)
        assertTextExists(Fixture.scheduleError, in: app)
        assertTextExists(Fixture.scheduleTitle, in: app)
        activateButton(Label.openProfile, in: app)
        activateButton(Label.schedules, in: app)
        assertTextExists(Label.createSchedule, in: app)
        XCTAssertFalse(
            textElement(Fixture.schedulePrompt, in: app).exists,
            "a Schedules entry appeared for the refused schedule idea"
        )
        activateButton(Label.closeProfile, in: app)

        activateButton("Yap: \(Fixture.chatTitle)", in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "accepting the chat idea did not open Chat"
        )
        assertTextExists(Fixture.chatPrompt, in: app)
        assertTextExists(Fixture.chatReply, in: app)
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

    @MainActor
    private func activateButton(_ label: String, in app: XCUIApplication) {
        let button = app.buttons[label].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 15), "button '\(label)' not found")
        E2EHarness.activate(button)
    }

}
