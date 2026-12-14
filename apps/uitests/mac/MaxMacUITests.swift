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

    /// The inspector's toggle sits at the trailing edge of the window
    /// toolbar, right of the panel it opens, and stays there in both states
    /// (task 534). The toggle is the only control that says it opens a panel,
    /// so a window-width midpoint is enough to tell the sides apart.
    @MainActor
    func testInspectorToggleStaysAtTheTrailingEdge() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 10), "no main window")

        let closed = app.buttons[E2EHarness.ID.showInspector].firstMatch
        XCTAssertTrue(closed.waitForExistence(timeout: 10), "no inspector toggle while closed")
        XCTAssertGreaterThan(
            closed.frame.midX, window.frame.midX,
            "the inspector toggle is not on the right side of the window"
        )

        E2EHarness.activate(closed)
        let open = app.buttons[E2EHarness.ID.hideInspector].firstMatch
        XCTAssertTrue(open.waitForExistence(timeout: 10), "the inspector did not open")
        XCTAssertGreaterThan(
            open.frame.midX, window.frame.midX,
            "the inspector toggle moved off the right side while the panel is open"
        )

        E2EHarness.activate(open)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.showInspector].waitForExistence(timeout: 10),
            "the inspector did not close"
        )
    }

    /// Activity reloads on reappear: open Etkinlik, go back to Sohbet,
    /// return to Etkinlik, and it loads again (empty state or rows, with
    /// the refresh toolbar button present both times).
    @MainActor
    func testActivityReloadsOnReappear() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        E2EHarness.openSidebarDestination("activity", in: app)
        assertActivityLoaded(in: app)

        E2EHarness.openSidebarDestination("chat", in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with Sohbet"
        )

        E2EHarness.openSidebarDestination("activity", in: app)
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

        E2EHarness.openSidebarDestination("activity", in: app)
        assertActivityLoaded(in: app)

        // A row that carries an approval ("Waiting for your approval: …")
        // is a button that opens the approval.
        let row = app.buttons[E2EHarness.ID.activityApprovalRow].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "waiting activity row not found")
        E2EHarness.activate(row)

        // The Approvals inspector opens on the chat: its pending row and
        // the row's allow button are the proof, not the toolbar button
        // (which is present whether the panel is open or not).
        let waiting = E2EHarness.element(E2EHarness.ID.approvalRowSummary, in: app)
        XCTAssertTrue(waiting.waitForExistence(timeout: 15), "Approvals panel did not open")
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.approvalRowAllow].waitForExistence(timeout: 5),
            "pending approval row has no Allow button"
        )
    }

    // MARK: - Sidebar and activity helpers

    /// Activity has loaded when its refresh button is up and the column
    /// shows the empty state or at least one row. A failed load shows an
    /// error line instead of either, so this fails rather than passing on
    /// the toolbar alone. Every row carries an `activity-row` identifier,
    /// so a row counts whatever its words say.
    @MainActor
    private func assertActivityLoaded(in app: XCUIApplication) {
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.activityRefresh].waitForExistence(timeout: 15),
            "Activity toolbar refresh button did not appear"
        )
        let predicate = NSPredicate(
            format: "identifier IN %@",
            [
                E2EHarness.ID.activityEmpty, E2EHarness.ID.activityRow,
                E2EHarness.ID.activityApprovalRow,
            ]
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
