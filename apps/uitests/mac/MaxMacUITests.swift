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
        try E2EHarness.sendMessageAndAwaitReply(in: app)
    }

    /// The inspector's live panel carries its status line and Expand
    /// button once the owner opens a stream, and its segments answer to
    /// their identifiers (task 579). Opening the segment alone starts no
    /// capture, so the test asks for the browser first. Identifiers only,
    /// never words.
    @MainActor
    func testLiveInspectorPanelIdentifiers() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear"
        )
        let show = app.buttons[E2EHarness.ID.showInspector].firstMatch
        XCTAssertTrue(show.waitForExistence(timeout: 10), "no inspector toggle")
        show.click()
        let liveSegment = app.buttons["inspector-segment-live"].firstMatch
        XCTAssertTrue(liveSegment.waitForExistence(timeout: 10), "no live segment")
        liveSegment.click()
        let openBrowser = app.buttons["inspector-open-browser"].firstMatch
        XCTAssertTrue(openBrowser.waitForExistence(timeout: 10), "no open-browser button")
        XCTAssertFalse(
            app.staticTexts["live-status-line"].exists,
            "status line showed before a stream was asked for"
        )
        openBrowser.click()
        XCTAssertTrue(
            app.staticTexts["live-status-line"].waitForExistence(timeout: 10),
            "live status line did not appear"
        )
        XCTAssertTrue(
            app.buttons["live-expand"].exists,
            "Expand button did not appear"
        )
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

    /// The Schedules page keeps one way to add a schedule: the plus in its
    /// title row, a labelled button (task 596; the review of PR 534 found the
    /// moved control had no test). Identifier and a non-empty label only.
    @MainActor
    func testSchedulesPageHasItsCreateControl() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.openRailDestination("schedules", in: app)
        let create = app.buttons["schedules-create"].firstMatch
        XCTAssertTrue(
            create.waitForExistence(timeout: 20),
            "no schedules-create button. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(create.label.isEmpty, "the create control has no VoiceOver label")
    }

    /// The rail replaces the sidebar (task 262): every destination icon
    /// switches the column and carries the selection, ⌘1 to ⌘6 do the
    /// same from the keyboard, the "Chats" pill opens the chat list
    /// panel, and the status pill floats over the chat. Identifiers and
    /// selection state only, never words.
    @MainActor
    func testRailNavigationAndShortcuts() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        XCTAssertTrue(
            app.buttons["mac-status-pill"].waitForExistence(timeout: 10),
            "status pill did not appear over the chat"
        )

        // One place per thing (decision 3317): opening the inspector
        // stands the status pill down, closing it brings the pill back.
        let inspectorShow = app.buttons["inspector-show"].firstMatch
        XCTAssertTrue(
            inspectorShow.waitForExistence(timeout: 10), "inspector toggle pill did not appear"
        )
        E2EHarness.activate(inspectorShow)
        XCTAssertTrue(
            app.buttons["mac-status-pill"].waitForNonExistence(timeout: 10),
            "status pill stayed over the chat with the inspector open"
        )
        let inspectorHide = app.buttons["inspector-hide"].firstMatch
        XCTAssertTrue(inspectorHide.waitForExistence(timeout: 10), "inspector did not open")
        E2EHarness.activate(inspectorHide)
        XCTAssertTrue(
            app.buttons["mac-status-pill"].waitForExistence(timeout: 10),
            "status pill did not return when the inspector closed"
        )

        for destination in ["feed", "ideas", "goals", "activity", "schedules", "chat"] {
            E2EHarness.openRailDestination(destination, in: app)
            assertRailSelected(destination, in: app)
        }
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with the chat icon"
        )

        // ⌘2 is Feed in rail order, ⌘1 is Chat again.
        app.typeKey("2", modifierFlags: .command)
        assertRailSelected("feed", in: app)
        app.typeKey("1", modifierFlags: .command)
        assertRailSelected("chat", in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with ⌘1"
        )

        // No "Chats" pill (task 856): the chat list is reached through
        // Search, and Esc closes the palette.
        XCTAssertFalse(
            app.buttons["mac-chats-pill"].firstMatch.exists,
            "Chats pill is still in the chat column"
        )
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(
            app.textFields["command-palette-search"].firstMatch
                .waitForExistence(timeout: 10),
            "command palette did not open on Cmd-K"
        )
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(
            app.textFields["command-palette-search"].firstMatch
                .waitForNonExistence(timeout: 10),
            "command palette did not close on Esc"
        )
    }

    /// The inspector's toggle floats at the trailing edge of the chat
    /// column, beside the panel it opens, and stays there in both states
    /// (task 534); the one Settings entry sits at the foot of the rail.
    /// The toggle is the only control that says it opens a panel, so a
    /// window-width midpoint is enough to tell the sides apart.
    @MainActor
    func testInspectorToggleStaysAtTheTrailingEdge() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 10), "no main window")

        let settings = app.buttons[E2EHarness.ID.railSettings].firstMatch
        XCTAssertTrue(settings.waitForExistence(timeout: 10), "no Settings icon on the rail")
        XCTAssertLessThan(
            settings.frame.midX, window.frame.midX,
            "the Settings entry is not on the rail side of the window"
        )
        XCTAssertGreaterThan(
            settings.frame.midY, window.frame.midY,
            "the Settings entry is not at the foot of the rail"
        )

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

    @MainActor
    private func assertRailSelected(_ destination: String, in app: XCUIApplication) {
        let icon = app.buttons[E2EHarness.ID.rail(destination)].firstMatch
        let selected = NSPredicate(format: "isSelected == true")
        let expectation = XCTNSPredicateExpectation(predicate: selected, object: icon)
        XCTAssertEqual(
            XCTWaiter.wait(for: [expectation], timeout: 10), .completed,
            "rail icon '\(destination)' did not take the selection"
        )
        // Task 794: removing the plate must not shrink the button to its glyph.
        XCTAssertGreaterThanOrEqual(icon.frame.width, 44)
        XCTAssertGreaterThanOrEqual(icon.frame.height, 44)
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

        E2EHarness.openRailDestination("activity", in: app)
        assertActivityLoaded(in: app)

        E2EHarness.openRailDestination("chat", in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 10),
            "composer did not return with Sohbet"
        )

        E2EHarness.openRailDestination("activity", in: app)
        assertActivityLoaded(in: app)
    }

    /// The scheduled-run chip in chat: collapsed, expands in place, opens the schedule
    /// editor. Guarded by `MAX_E2E_SCHEDULED_CHIP=1`; see `ScheduledChipFlow`.
    @MainActor
    func testScheduledChip() async throws {
        try await ScheduledChipFlow.run(in: self)
    }

    /// A waiting scheduled run's activity row opens the Onaylar panel.
    ///
    /// Guarded by `MAX_E2E_WAITING_APPROVAL=1`: the waiting-approval
    /// phase seeds a one-off ask_risky schedule on the scripted provider
    /// and waits for its run to pend on an approval before setting the
    /// flag. Without the flag this test skips.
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

        E2EHarness.openRailDestination("activity", in: app)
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

    // MARK: - Rail and activity helpers

    /// Activity has loaded when its page frame is up and the column
    /// shows the empty state or at least one row. A failed load shows an
    /// error line instead of either, so this fails rather than passing on
    /// the frame alone. Every row carries an `activity-row` identifier,
    /// so a row counts whatever its words say.
    @MainActor
    private func assertActivityLoaded(in app: XCUIApplication) {
        XCTAssertTrue(
            E2EHarness.element("activity-page-title", in: app)
                .waitForExistence(timeout: 15),
            "Activity page frame did not appear"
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
