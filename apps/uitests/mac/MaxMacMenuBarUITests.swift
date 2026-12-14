import XCTest

/// The app itself notices work, not only an open menu (task 446): while an
/// approval waits, the menu bar item says so without any chat being open,
/// and it goes back to idle once the owner decides.
///
/// Guarded by the approvals phase (`MAX_E2E_APPROVALS=1`), because it needs
/// one approval from `apps/uitests/fixtures/approvals.json`. The Dock badge
/// carries the same count, but the Dock belongs to another process, so the
/// panel's status line is the proof here.
final class MaxMacMenuBarUITests: XCTestCase {

    /// Turkish labels, each the `tr` value of a shipped string.
    private enum Label {
        /// MaxKit's needs-you status line, "Max needs you · %lld approvals".
        static let needsYou = "Max seni bekliyor"
        /// MaxKit's idle status line, "Max is idle".
        static let idle = "Max boşta"
        /// The panel's report row, which only an open panel holds.
        static let panelMarker = "menu-bar-report-problem"
        /// Approval card deny button, "Deny".
        static let deny = "Reddet"
        /// The denied reply the fixture scripts.
        static let deniedText = "E2E reddedildi: izin verilmedi, duruyorum."
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The status line says the approval waits, and idle once denied.
    @MainActor
    func testTheMenuBarSaysNeedsYouWhileAnApprovalWaits() async throws {
        let app = try launchAskingChat()
        send(E2EHarness.outgoingText, in: app)
        XCTAssertTrue(
            app.buttons[Label.deny].waitForExistence(timeout: 15),
            "the approval card did not appear. Accessibility tree:\n\(app.debugDescription)"
        )

        // The poller runs for the app, so the item knows this without the
        // panel ever having been opened.
        openMenuBarPanel(in: app)
        assertStatusLine(Label.needsYou, in: app)
        closeMenuBarPanel(in: app)

        E2EHarness.activate(app.buttons[Label.deny].firstMatch)
        let denied = E2EHarness.transcriptElement(containingLabel: Label.deniedText, in: app)
        XCTAssertTrue(
            denied.waitForExistence(timeout: 15),
            "denying did not end the run. Accessibility tree:\n\(app.debugDescription)"
        )

        openMenuBarPanel(in: app)
        assertStatusLine(Label.idle, in: app)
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
        let send = app.buttons[E2EHarness.Label.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
    }

    // MARK: - Menu bar helpers

    /// The panel's status line, by the words it shows. The line is one
    /// accessibility element labeled with the status title; a plain SwiftUI
    /// text can carry it as its value instead, so both match.
    @MainActor
    private func statusLine(containing text: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)
            .matching(NSPredicate(format: "label CONTAINS %@ OR value CONTAINS %@", text, text))
            .firstMatch
    }

    /// Waits until the open panel's status line says `text`.
    @MainActor
    private func assertStatusLine(_ text: String, in app: XCUIApplication) {
        let line = statusLine(containing: text, in: app)
        XCTAssertTrue(
            line.waitForExistence(timeout: 20),
            "the menu bar never said '\(text)'. Accessibility tree:\n\(app.debugDescription)"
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
        app.buttons[Label.panelMarker].firstMatch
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
