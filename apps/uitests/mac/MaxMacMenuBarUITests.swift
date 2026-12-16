import XCTest

/// The app itself notices work, not only an open menu (task 446): while an
/// approval waits, the menu bar item says so without any chat being open,
/// and it goes back to idle once the owner decides.
///
/// Guarded by the approvals phase (`MAX_E2E_APPROVALS=1`), because it needs
/// one approval from `apps/uitests/fixtures/approvals.json`. The Dock badge
/// carries the same count, but the Dock belongs to another process, so the
/// panel's status line is the proof here.
///
/// Every lookup is an accessibility identifier, never a visible word: the
/// apps are localized, and the status line carries a locale-free state token
/// (`menu-bar-status-<state>`).
final class MaxMacMenuBarUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The status line says the approval waits, and idle once denied.
    @MainActor
    func testTheMenuBarSaysNeedsYouWhileAnApprovalWaits() async throws {
        let app = try launchAskingChat()
        send(E2EHarness.outgoingText, in: app)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.approvalCardDeny].waitForExistence(timeout: 15),
            "the approval card did not appear. Accessibility tree:\n\(app.debugDescription)"
        )

        // The poller runs for the app, so the item knows this without the
        // panel ever having been opened.
        openMenuBarPanel(in: app)
        assertStatus("needs-you", in: app)
        closeMenuBarPanel(in: app)

        let deny = app.buttons[E2EHarness.ID.approvalCardDeny]
        E2EHarness.activate(deny.firstMatch)
        // The card goes away only once the run ends, so this is the proof that
        // the decision arrived; what the reply says is the approval tests' job.
        XCTAssertTrue(
            deny.waitForNonExistence(timeout: 15),
            "denying did not end the run. Accessibility tree:\n\(app.debugDescription)"
        )

        openMenuBarPanel(in: app)
        assertStatus("idle", in: app)
    }

    /// The kill switch asks inside the panel, without a dialog or a default
    /// Return action, and stops the waiting run once confirmed.
    @MainActor
    func testStopEverythingAsksInlineThenStopsTheRun() async throws {
        let app = try launchAskingChat()
        send(E2EHarness.outgoingText, in: app)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.approvalCardDeny].waitForExistence(timeout: 15),
            "the approval card did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        openMenuBarPanel(in: app)
        let approvals = app.buttons["menu-bar-approvals"].firstMatch
        XCTAssertTrue(
            approvals.waitForExistence(timeout: 15),
            "the pending-approvals row did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        let stop = app.buttons["menu-bar-stop"].firstMatch
        XCTAssertTrue(stop.waitForExistence(timeout: 10), "no Stop everything row")
        let enabled = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isEnabled == true"), object: stop
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [enabled], timeout: 15), .completed,
            "Stop everything stayed disabled while a run waited. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(stop)
        let confirm = app.buttons["menu-bar-stop-confirm"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 10), "the inline stop question did not open")
        E2EHarness.activate(confirm)
        XCTAssertTrue(
            E2EHarness.element("menu-bar-result", in: app).waitForExistence(timeout: 15),
            "the menu bar did not show the stop result. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            E2EHarness.element(E2EHarness.ID.approvalCardDeny, in: app)
                .waitForNonExistence(timeout: 15),
            "stopping did not end the waiting run"
        )
    }

    // MARK: - Chat helpers

    /// The app on a new chat with "Ask before risky actions" turned on, or a
    /// skip outside the approvals phase.
    @MainActor
    private func launchAskingChat() throws -> XCUIApplication {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_APPROVALS"] ?? ""
        try XCTSkipUnless(flag == "1", "MAX_E2E_APPROVALS is not 1; not this test's phase.")
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        E2EHarness.turnOnAskFirst(in: app)
        return app
    }

    /// Types `text` into the composer and sends it.
    @MainActor
    private func send(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(text)
        let send = app.buttons[E2EHarness.ID.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
    }

    // MARK: - Menu bar helpers

    /// The panel's status line, by the state token its identifier carries.
    @MainActor
    private func statusLine(_ state: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)[E2EHarness.ID.menuBarStatus(state)].firstMatch
    }

    /// Waits until the open panel's status line reports `state` (`idle`,
    /// `needs-you`, `working`, `not-running`).
    @MainActor
    private func assertStatus(_ state: String, in app: XCUIApplication) {
        let line = statusLine(state, in: app)
        XCTAssertTrue(
            line.waitForExistence(timeout: 20),
            "the menu bar never reported \(state). Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Clicks the status item and waits for its panel.
    @MainActor
    private func openMenuBarPanel(in app: XCUIApplication) {
        E2EHarness.activate(menuBarItem(in: app))
        XCTAssertTrue(
            panelMarker(in: app).waitForExistence(timeout: 10),
            "the menu bar panel did not open. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Clicks the item again so the panel is gone before the chat takes a
    /// click: the first click outside a menu bar panel only dismisses it.
    @MainActor
    private func closeMenuBarPanel(in app: XCUIApplication) {
        E2EHarness.activate(menuBarItem(in: app))
        XCTAssertTrue(
            panelMarker(in: app).waitForNonExistence(timeout: 10),
            "the menu bar panel stayed open. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// A control only the open panel holds.
    @MainActor
    private func panelMarker(in app: XCUIApplication) -> XCUIElement {
        app.buttons[E2EHarness.ID.menuBarReportProblem].firstMatch
    }

    /// The status item in the menu bar, which XCUITest exposes as a status
    /// item of the app under test.
    @MainActor
    private func menuBarItem(in app: XCUIApplication) -> XCUIElement {
        let item = app.statusItems.firstMatch
        XCTAssertTrue(
            item.waitForExistence(timeout: 10),
            "no menu bar item for Max. Accessibility tree:\n\(app.debugDescription)"
        )
        return item
    }
}
