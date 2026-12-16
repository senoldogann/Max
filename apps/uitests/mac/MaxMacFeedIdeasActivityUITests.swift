import XCTest

/// The Feed, Ideas and Activity pages inside the Mac page frame
/// (`docs/mac-design.md` step 6), against a real local maxd with the
/// scripted provider: each page's frame title and ellipsis Refresh,
/// the feed reloading from its ellipsis, the "New ideas" generate
/// pill in the Ideas title row, and an Activity row opening its run
/// sheet and then its chat. Identifiers only, never localized copy.
///
/// The feed has no generate of its own to drive: the engine stores
/// no feed prompt, so the page's action is Refresh and generation
/// stays the Ideas pill (its batch flow is the ideas phase's own
/// test, which owns the scripted turns). Each page is also captured
/// light and dark, the step's screenshot check beside the screen
/// tour's stops.
final class MaxMacFeedIdeasActivityUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testFeedIdeasAndActivityPagesInFrame() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        for dark in [false, true] {
            let app = E2EHarness.launch(dataDirectory: dataDirectory, dark: dark)
            XCTAssertTrue(
                E2EHarness.composer(in: app).waitForExistence(timeout: 20),
                "composer did not appear; the chat is the landing screen"
            )
            if !dark {
                // One finished run, so the timeline has a row of this
                // test's own to open whatever the fixture already held.
                E2EHarness.startNewChat(in: app)
                try E2EHarness.sendMessageAndAwaitReply(in: app)
            }
            assertFeedPage(in: app, dark: dark)
            assertIdeasPage(in: app, dark: dark)
            assertActivityPage(in: app, dark: dark)
            if dark {
                assertActivityRowOpensItsChat(in: app)
            }
            app.terminate()
        }
    }

    // MARK: - Pages

    /// Feed in the frame, reloading from the ellipsis Refresh: the
    /// loaded page shows its empty state or a post row, never a
    /// spinner left running.
    @MainActor
    private func assertFeedPage(in app: XCUIApplication, dark: Bool) {
        E2EHarness.openRailDestination("feed", in: app)
        assertPageFrame("feed-page", refresh: "feed-page-refresh", in: app)
        clickMenuItem("feed-page-refresh", menu: "feed-page-menu", in: app)
        let loaded = app.descendants(matching: .any).matching(
            NSPredicate(format: "identifier IN %@", ["feed-empty", "feed-row"])
        ).firstMatch
        XCTAssertTrue(
            loaded.waitForExistence(timeout: 20),
            "Feed showed neither its empty state nor a post row. "
                + "Accessibility tree:\n" + app.debugDescription
        )
        // A post row carries its Discuss capsule and ellipsis menu
        // (task 662); the empty state has neither to show.
        if app.buttons["feed-row"].firstMatch.exists {
            E2EHarness.assertExists("feed-discuss", in: app)
            E2EHarness.assertExists("feed-row-menu", in: app)
        }
        capture("feed-page", dark: dark)
    }

    /// Ideas in the frame: the generate pill stands in the title
    /// row, and the ellipsis holds the plain reload. Generating a
    /// batch is not driven here; the ideas phase owns those turns.
    @MainActor
    private func assertIdeasPage(in app: XCUIApplication, dark: Bool) {
        E2EHarness.openRailDestination("ideas", in: app)
        assertPageFrame("ideas-page", refresh: "ideas-page-refresh", in: app)
        let generate = app.buttons["ideas-new"].firstMatch
        XCTAssertTrue(
            generate.waitForExistence(timeout: 15),
            "no New ideas pill in the Ideas title row"
        )
        XCTAssertFalse(generate.label.isEmpty, "the New ideas pill has no VoiceOver label")
        capture("ideas-page", dark: dark)
    }

    /// Activity in the frame, with the row the sent message made.
    @MainActor
    private func assertActivityPage(in app: XCUIApplication, dark: Bool) {
        E2EHarness.openRailDestination("activity", in: app)
        assertPageFrame("activity-page", refresh: "activity-page-refresh", in: app)
        let row = app.buttons[E2EHarness.ID.activityRow].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 20),
            "no activity row for the sent message. Accessibility tree:\n"
                + app.debugDescription
        )
        // Task 670: a Mac content-page row is at least 28 pt tall.
        XCTAssertGreaterThanOrEqual(
            row.frame.height, 28,
            "activity row is shorter than the 28 pt Mac row minimum"
        )
        // Right click offers the row's destination (task 662).
        row.rightClick()
        XCTAssertTrue(
            app.menuItems["activity-row-open"].firstMatch.waitForExistence(timeout: 10),
            "no open item in the activity row's context menu"
        )
        app.typeKey(.escape, modifierFlags: [])
        capture("activity-page", dark: dark)
    }

    /// A timeline row opens its run sheet, and the sheet's Open
    /// conversation lands in that row's chat: the composer is back
    /// and the page title is gone.
    @MainActor
    private func assertActivityRowOpensItsChat(in app: XCUIApplication) {
        let row = app.buttons[E2EHarness.ID.activityRow].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "no activity row to open")
        E2EHarness.activate(row)
        let open = app.buttons["run-sheet-open-conversation"].firstMatch
        XCTAssertTrue(
            open.waitForExistence(timeout: 15),
            "the activity row opened no run sheet. Accessibility tree:\n"
                + app.debugDescription
        )
        E2EHarness.activate(open)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "Open conversation did not land in the row's chat"
        )
        XCTAssertTrue(
            E2EHarness.element("activity-page-title", in: app)
                .waitForNonExistence(timeout: 10),
            "the Activity page is still showing after opening the chat"
        )
    }

    // MARK: - Helpers

    /// The frame is up: its title, its ellipsis button with a label,
    /// and the Refresh action inside the ellipsis menu.
    @MainActor
    private func assertPageFrame(_ page: String, refresh: String, in app: XCUIApplication) {
        E2EHarness.assertExists("\(page)-title", in: app)
        let menu = E2EHarness.element("\(page)-menu", in: app)
        XCTAssertTrue(menu.waitForExistence(timeout: 10), "no ellipsis button for \(page)")
        XCTAssertFalse(menu.label.isEmpty, "the ellipsis button has no VoiceOver label")
        E2EHarness.activate(menu)
        let item = app.menuItems[refresh].firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "no Refresh in the \(page) menu")
        app.typeKey(.escape, modifierFlags: [])
    }

    @MainActor
    private func clickMenuItem(_ item: String, menu: String, in app: XCUIApplication) {
        let button = E2EHarness.element(menu, in: app)
        XCTAssertTrue(button.waitForExistence(timeout: 10), "no ellipsis button '\(menu)'")
        E2EHarness.activate(button)
        let menuItem = app.menuItems[item].firstMatch
        XCTAssertTrue(menuItem.waitForExistence(timeout: 10), "no '\(item)' menu item")
        menuItem.click()
    }

    /// One screenshot of the whole screen, named after the page and
    /// the appearance, kept whatever the test's outcome.
    @MainActor
    private func capture(_ page: String, dark: Bool) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = "\(page)-\(dark ? "dark" : "light")"
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
