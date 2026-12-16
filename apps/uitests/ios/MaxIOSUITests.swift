import XCTest

/// iOS end-to-end flows against a real local maxd with the scripted
/// provider (task 91, slice 2).
///
/// No pairing in the Simulator: it shares the Mac's loopback and
/// filesystem, so the app reads the local device token from the
/// `MAX_DATA_DIR` the harness passes at launch and connects to maxd
/// directly (`IOSConnection`). A device build has no such path and shows
/// the pairing screen instead; these tests run in the Simulator only.
/// Every test skips when the runner passed no data directory.
final class MaxIOSUITests: XCTestCase {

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

    /// No run is using the browser or the Mac in the scripted reply, so
    /// the chrome's watch button and the mini player stay away: they
    /// appear only while a live picture exists (task 579). Identifiers
    /// only, never words.
    @MainActor
    func testWatchButtonAndMiniPlayerHideWithoutALiveRun() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        XCTAssertFalse(
            app.buttons["chrome-watch-live"].exists,
            "watch button showed without a live run"
        )
        XCTAssertFalse(
            app.otherElements["live-mini-player"].exists,
            "mini player showed without a live run"
        )
        XCTAssertFalse(
            app.otherElements["live-mini-pill"].exists,
            "mini pill showed without a live run"
        )
    }

    /// The composer rim mini-mascot (task 898): absent with an empty
    /// composer, present and fully inside the window while typing,
    /// gone again once the text is sent.
    @MainActor
    func testComposerMascotShowsOnlyWhileTyping() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 20), "composer did not appear")
        let mascot = E2EHarness.element(E2EHarness.ID.composerMascot, in: app)
        XCTAssertFalse(mascot.exists, "composer mascot shows with an empty composer")

        composer.tap()
        composer.typeText("Merhaba Max")
        XCTAssertTrue(
            mascot.waitForExistence(timeout: 10),
            "composer mascot did not appear while typing. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            app.windows.firstMatch.frame.contains(mascot.frame),
            "composer mascot frame \(mascot.frame) is clipped by the window \(app.windows.firstMatch.frame)"
        )
        let attachment = XCTAttachment(screenshot: app.windows.firstMatch.screenshot())
        attachment.name = "composer-mascot-typing"
        attachment.lifetime = .keepAlways
        add(attachment)

        let send = app.buttons[E2EHarness.ID.send].firstMatch
        XCTAssertTrue(send.waitForExistence(timeout: 10), "no send button")
        send.tap()
        XCTAssertTrue(
            mascot.waitForNonExistence(timeout: 10),
            "composer mascot stayed after the text was sent"
        )
    }

    /// The same launch with the app pinned to dark appearance through its
    /// own appearance choice. This only proves the app launches and
    /// reaches the composer in dark mode; it does not screenshot-verify
    /// the palette, and it does not change the simulator's appearance.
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

    /// The tab bar still switches destinations (task 377 item 5): the tests
    /// open tabs through the drawer rows, and the bar itself sat untested
    /// until then. Taps the third tab (Ideas) and the first (Chat) by
    /// position because the tab labels are localized.
    @MainActor
    func testTabBarSwitchesToIdeasAndBack() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        let bar = app.tabBars.firstMatch
        XCTAssertTrue(bar.waitForExistence(timeout: 10), "no tab bar on the chat screen")
        XCTAssertGreaterThanOrEqual(
            bar.buttons.count, 4, "the tab bar does not show its four destinations"
        )
        bar.buttons.element(boundBy: 2).tap()
        XCTAssertTrue(
            app.buttons["ideas-new"].waitForExistence(timeout: 15),
            "the Ideas tab did not show its screen. Accessibility tree:\n\(app.debugDescription)"
        )
        bar.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 15),
            "the Chat tab did not return to the chat"
        )
    }

    @MainActor
    func testProfileIdentityCardsStayCompactAndOpenMemory() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        openProfileSegment("soulAndMemory", in: app)
        E2EHarness.assertCompactMemoryCards(in: app)
        // The viewer the cards opened offers Edit once, not in its
        // more menu as well (task 905).
        E2EHarness.assertMemoryViewerOffersEditOnce(in: app)
    }

    /// The profile reserves no large blank picture before the owner asks for
    /// a stream. Only the two explicit start actions are present (task 594).
    @MainActor
    func testIdleLiveCardsAreCompactAndNeverStartCapture() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        openProfileSegment("liveView", in: app)
        for surface in ["browser", "desktop"] {
            let card = E2EHarness.element("profile-live-\(surface)-card", in: app)
            let start = app.buttons["profile-live-\(surface)-start"].firstMatch
            XCTAssertTrue(card.waitForExistence(timeout: 10))
            XCTAssertLessThanOrEqual(card.frame.height, 100)
            XCTAssertTrue(start.exists)
        }
        XCTAssertFalse(app.buttons["profile-live-desktop-stop"].exists)
    }

    /// The profile's Schedules segment keeps one way to add a schedule: the
    /// plus at the trailing end of its top line, a labelled button (task 596;
    /// the review of PR 534 found the moved control had no test). Identifiers
    /// and a non-empty label only, never words.
    @MainActor
    func testSchedulesSegmentHasItsCreateControl() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        openProfileSegment("schedules", in: app)
        let create = app.buttons["schedules-create"].firstMatch
        XCTAssertTrue(
            create.waitForExistence(timeout: 20),
            "no schedules-create button. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(create.label.isEmpty, "the create control has no VoiceOver label")
    }
    /// The scheduled-run chip in chat: collapsed, expands in place, opens the schedule
    /// editor. Guarded by `MAX_E2E_SCHEDULED_CHIP=1`; see `ScheduledChipFlow`.
    @MainActor
    func testScheduledChip() async throws {
        try await ScheduledChipFlow.run(in: self)
    }

    @MainActor
    private func openProfileSegment(_ identifier: String, in app: XCUIApplication) {
        let opener = app.buttons[E2EHarness.ID.openProfile].firstMatch
        E2EHarness.requireConnected(
            opener, what: "the profile opener (\(E2EHarness.ID.openProfile))", in: app
        )
        E2EHarness.activate(opener)
        // On a chat the circle opens a menu (share, profile) instead of the profile.
        let profileItem = app.buttons[E2EHarness.ID.openProfileMenuItem].firstMatch
        if profileItem.waitForExistence(timeout: 3) {
            E2EHarness.activate(profileItem)
        }
        let segment = app.buttons["profile-segment-\(identifier)"].firstMatch
        XCTAssertTrue(segment.waitForExistence(timeout: 10), "no \(identifier) segment")
        E2EHarness.activate(segment)
    }
}
