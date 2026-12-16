import XCTest

/// The iOS screen tour: one screenshot of every main screen and sheet, named
/// after the screen, so the lead can compare the real app with the design
/// without launching it (task 299, mirroring the Mac tour of task 578).
///
/// `apps/scripts/ios-screen-tour.sh` runs it in Turkish and in English
/// against the scripted maxd; each run walks the screens light and dark, so
/// one run keeps one language's screens in both appearances. The stops assert
/// accessibility identifiers only, never words. A plain `xcodebuild test`
/// skips the tour (`MAX_E2E_TOUR` is not `ios`), so the shared iOS phase
/// stays as it was.
final class MaxIOSTourUITests: XCTestCase {

    private enum Appearance: String, CaseIterable {
        case light
        case dark
    }

    private var language: String {
        ProcessInfo.processInfo.environment["MAX_E2E_TOUR_LANGUAGE"] == "tr" ? "tr" : "en"
    }

    private var appearance = Appearance.light

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testEveryScreenInBothAppearances() throws {
        let tour = ProcessInfo.processInfo.environment["MAX_E2E_TOUR"] ?? ""
        try XCTSkipUnless(
            tour == "ios",
            "MAX_E2E_TOUR is '\(tour)', not 'ios'; apps/scripts/ios-screen-tour.sh runs the tour."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
        for appearance in Appearance.allCases {
            self.appearance = appearance
            capturePairing()
            let app = launch(dataDirectory: dataDirectory)
            try walk(in: app)
            app.terminate()
        }
    }

    // MARK: - The walk

    @MainActor
    private func walk(in app: XCUIApplication) throws {
        E2EHarness.assertExists(E2EHarness.ID.composer, in: app)
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        dismissKeyboard(in: app)
        capture("chat")

        // A long chat resting at its bottom: five more exchanges overflow the
        // screen, and the jump-to-end pill, when it shows, returns to the end.
        for _ in 0..<5 { try E2EHarness.sendMessageAndAwaitReply(in: app) }
        dismissKeyboard(in: app)
        let jump = app.buttons["chat-jump-to-end"].firstMatch
        if jump.waitForExistence(timeout: 3) { E2EHarness.activate(jump) }
        capture("chat-long")

        E2EHarness.activate(E2EHarness.composer(in: app))
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10), "no keyboard")
        capture("chat-keyboard")
        dismissKeyboard(in: app)

        E2EHarness.openDrawer(in: app)
        E2EHarness.assertExists(E2EHarness.ID.newChat, in: app)
        capture("drawer")
        captureDestination("feed", in: app)
        captureDestination("ideas", in: app)
        captureDestination("goals", in: app)
        captureDestination("chat", in: app)

        try captureProfile(in: app)
        captureSettings(in: app)
    }

    /// One drawer destination: the drawer closes and the destination's tab is
    /// the selected one, so the screenshot shows that screen.
    @MainActor
    private func captureDestination(_ destination: String, in app: XCUIApplication) {
        if !app.buttons[E2EHarness.ID.drawerTab(destination)].firstMatch.exists {
            E2EHarness.openDrawer(in: app)
        }
        let row = app.buttons[E2EHarness.ID.drawerTab(destination)].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "no drawer row '\(destination)'")
        E2EHarness.activate(row)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.newChat].firstMatch.waitForNonExistence(timeout: 10),
            "the drawer stayed open over '\(destination)'"
        )
        capture(destination == "chat" ? "chat-returned" : destination)
    }

    /// The profile sheet's five segments, then the schedule editor its
    /// Schedules segment opens.
    @MainActor
    private func captureProfile(in app: XCUIApplication) throws {
        let opener = app.buttons[E2EHarness.ID.openProfile].firstMatch
        E2EHarness.requireConnected(opener, what: "the profile opener", in: app)
        E2EHarness.activate(opener)
        let profileItem = app.buttons[E2EHarness.ID.openProfileMenuItem].firstMatch
        if profileItem.waitForExistence(timeout: 3) { E2EHarness.activate(profileItem) }
        for segment in ["activity", "approvals", "liveView", "schedules", "soulAndMemory"] {
            let button = app.buttons["profile-segment-\(segment)"].firstMatch
            XCTAssertTrue(button.waitForExistence(timeout: 10), "no profile segment '\(segment)'")
            E2EHarness.activate(button)
            capture("profile-\(segment)")
            if segment == "schedules" { captureScheduleEditor(in: app) }
        }
        E2EHarness.activate(app.buttons[E2EHarness.ID.closeProfile].firstMatch)
    }

    @MainActor
    private func captureScheduleEditor(in app: XCUIApplication) {
        let create = app.buttons["schedules-create"].firstMatch
        XCTAssertTrue(create.waitForExistence(timeout: 10), "no schedules-create button")
        E2EHarness.activate(create)
        E2EHarness.assertExists("schedule-editor-prompt", in: app)
        capture("schedules-editor")
        app.swipeDown()
        XCTAssertTrue(
            E2EHarness.element("schedule-editor-prompt", in: app)
                .waitForNonExistence(timeout: 10),
            "the schedule editor stayed open"
        )
    }

    @MainActor
    private func captureSettings(in app: XCUIApplication) {
        E2EHarness.openDrawer(in: app)
        let settings = app.buttons[E2EHarness.ID.openSettings].firstMatch
        XCTAssertTrue(settings.waitForExistence(timeout: 10), "no drawer settings button")
        E2EHarness.activate(settings)
        let row = app.descendants(matching: .any)
            .matching(NSPredicate(format: "identifier BEGINSWITH 'settings-row-'"))
            .firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "no settings row. Accessibility tree:\n\(app.debugDescription)"
        )
        capture("settings")
    }

    /// The pairing screen: a launch whose data directory holds no token is
    /// unpaired in the Simulator, which is the screen a new iPhone shows.
    @MainActor
    private func capturePairing() {
        let app = launch(dataDirectory: "/nonexistent/max-tour-no-token")
        E2EHarness.assertExists("pairing-screen", in: app)
        capture("pairing")
        app.terminate()
    }

    // MARK: - Launching and capturing

    @MainActor
    private func launch(dataDirectory: String) -> XCUIApplication {
        let app = XCUIApplication()
        E2EHarness.pointAtTestMaxd(app, dataDirectory: dataDirectory)
        app.launchArguments += [
            "-AppleLanguages", "(\(language))",
            "-AppleLocale", language == "tr" ? "tr_TR" : "en_US",
            "-onboardingDismissed", "YES",
            "-ownerNotesSkipped", "YES",
            "-appearance", appearance.rawValue,
        ]
        app.launch()
        return app
    }

    /// The chat scroll dismisses the keyboard at once
    /// (`scrollDismissesKeyboard(.immediately)`); a swipe on the transcript
    /// is that scroll.
    @MainActor
    private func dismissKeyboard(in app: XCUIApplication) {
        guard app.keyboards.firstMatch.exists else { return }
        app.swipeDown()
        XCTAssertTrue(
            app.keyboards.firstMatch.waitForNonExistence(timeout: 10),
            "the keyboard stayed up"
        )
    }

    /// One screenshot of the whole screen, named after the screen, the
    /// appearance and the language, kept whatever the test's outcome.
    @MainActor
    private func capture(_ screen: String) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = "\(screen)-\(appearance.rawValue)-\(language)"
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
