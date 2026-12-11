import XCTest

/// Mac end-to-end flows against a real local maxd with the scripted
/// provider (task 91, slice 2). No pairing: the Mac app reads the local
/// device token from the `MAX_DATA_DIR` the harness passes at launch.
/// Every test skips when the runner passed no data directory.
final class MaxMacUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Chat send and reply: type in the composer, tap send, and the
    /// scripted provider's reply bubble appears.
    @MainActor
    func testChatSendAndScriptedReply() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.sendMessageAndAwaitReply(in: app)
    }

    /// The same launch with the app pinned to dark appearance. This only
    /// proves the app launches and reaches the composer in dark mode; it
    /// does not screenshot-verify the palette.
    @MainActor
    func testChatLaunchesInDarkMode() throws {
        let app = E2EHarness.launch(
            dataDirectory: try E2EHarness.requireDataDirectory(), dark: true
        )
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear in dark mode"
        )
    }

    /// Activity reloads on reappear: open Etkinlik, go back to Ana sohbet,
    /// return to Etkinlik, and it loads again (empty state or rows, with
    /// the refresh toolbar button present both times).
    @MainActor
    func testActivityReloadsOnReappear() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        openSidebarDestination(E2EHarness.Label.activity, in: app)
        assertActivityLoaded(in: app)

        openSidebarDestination(E2EHarness.Label.mainChat, in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with Ana sohbet"
        )

        openSidebarDestination(E2EHarness.Label.activity, in: app)
        assertActivityLoaded(in: app)
    }

    /// A waiting scheduled run's activity row opens the Onaylar panel.
    ///
    /// Guarded by `MAX_E2E_WAITING_APPROVAL=1`: seeding a scheduled run
    /// that is waiting on an approval needs engine support that does not
    /// exist yet, so the runner sets the flag only when it has arranged
    /// that state itself. Without the flag this test skips.
    @MainActor
    func testWaitingScheduledRunRowOpensApprovals() throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_WAITING_APPROVAL"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_WAITING_APPROVAL is not 1; no waiting scheduled run was seeded."
        )
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        openSidebarDestination(E2EHarness.Label.activity, in: app)
        assertActivityLoaded(in: app)

        // The row shows the localized waiting detail ("Onayınızı
        // bekliyor: …", MaxKit "Waiting for your approval: %@"); its
        // accessibility label contains it, and the row is a button that
        // opens the approval.
        let row = app.buttons
            .matching(NSPredicate(format: "label CONTAINS %@", "Onayınızı bekliyor"))
            .firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "waiting activity row not found")
        E2EHarness.activate(row)

        // The Onaylar inspector opens on the chat: its pending section and
        // the allow button are the proof, not the toolbar button (which is
        // present whether the panel is open or not).
        let waiting = E2EHarness.element(
            containingLabel: E2EHarness.Label.waitingForYou, in: app
        )
        XCTAssertTrue(waiting.waitForExistence(timeout: 15), "Onaylar panel did not open")
        XCTAssertTrue(
            app.buttons[E2EHarness.Label.allow].waitForExistence(timeout: 5),
            "pending approval row has no '\(E2EHarness.Label.allow)' button"
        )
    }

    // MARK: - Sidebar and activity helpers

    /// Clicks a sidebar destination by its Turkish title. The row surfaces
    /// as a cell wrapping a static text, so try the cell first and fall
    /// back to the text itself.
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

    /// Activity has loaded when its refresh button is up and the column
    /// shows the empty state or at least one row. A failed load shows an
    /// error line instead of either, so this fails rather than passing on
    /// the toolbar alone. Row labels start with what was asked and name
    /// the chat they came from ("…, Ana sohbet · …", "…, Zamanlanmış
    /// iş · …", or a waiting row's "Onayınızı bekliyor: …"); the " ·"
    /// keeps the sidebar's own "Ana sohbet" row from counting as a row.
    @MainActor
    private func assertActivityLoaded(in app: XCUIApplication) {
        XCTAssertTrue(
            app.buttons[E2EHarness.Label.refresh].waitForExistence(timeout: 15),
            "Etkinlik toolbar '\(E2EHarness.Label.refresh)' did not appear"
        )
        // On macOS a plain SwiftUI Text exposes its string as the
        // accessibility value, not the label; rows carry explicit labels.
        let predicate = NSPredicate(
            format: "label == %@ OR value == %@ OR label CONTAINS %@ OR label CONTAINS %@"
                + " OR label CONTAINS %@",
            E2EHarness.Label.activityEmpty,
            E2EHarness.Label.activityEmpty,
            "Zamanlanmış iş ·",
            "\(E2EHarness.Label.mainChat) ·",
            "Onayınızı bekliyor"
        )
        let loaded = app.descendants(matching: .any).matching(predicate).firstMatch
        if !loaded.waitForExistence(timeout: 15) {
            XCTFail(
                "Etkinlik showed neither its empty state nor a row. Accessibility tree:\n"
                    + app.debugDescription
            )
        }
    }
}
