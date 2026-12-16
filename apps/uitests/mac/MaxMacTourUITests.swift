#if os(macOS)
    import XCTest

    /// The screen tour: one screenshot of every Mac page, named after the page,
    /// so the lead can compare the real app with `docs/design/macos.md` (macOS) and
    /// the Mac mockup without launching it (task 578).
    ///
    /// The tour takes two passes against a real scripted maxd. `chat` walks the
    /// seeded chat and the pages around it, the pairing sheet and prompt, and
    /// the three connection screens pinned by the test-mode fixture
    /// (`MAX_TOUR_CONNECTION`, task 665: starting is gone before a screenshot
    /// and the tour's maxd cannot mismatch the app); `approvals` has a card
    /// waiting and walks it with the Approvals inspector. `MAX_E2E_TOUR` picks
    /// the pass, and each test runs both appearances, so one `xcodebuild` run
    /// keeps one language's pages in light and dark.
    /// `apps/scripts/mac-screen-tour.sh` runs the four combinations and
    /// exports the PNGs.
    ///
    /// The stops assert accessibility identifiers only, never words: a page is
    /// reached when its own identifier is there, so the tour does not fail on a
    /// wording change. The screenshots are what the reader compares.
    final class MaxMacTourUITests: XCTestCase {

        /// The stops' names; the exported file is `<name>-<appearance>-<language>`.
        private enum Page {
            static let onboarding = "onboarding"
            static let chat = "chat-history"
            static let commandPalette = "command-palette"
            static let approvalCard = "approval-card"
            static let activityInspector = "activity-inspector"
            static let approvalsInspector = "approvals-inspector"
            static let liveInspector = "live-inspector"
            static let memoryInspector = "memory-inspector"
            static let activity = "activity"
            static let feed = "feed"
            static let ideas = "ideas"
            static let goals = "goals"
            static let schedules = "schedules"
            static let settingsDevices = "settings-devices"
            static let settingsPermissions = "settings-permissions"
            static let settingsAppearance = "settings-appearance"
            static let settingsDictation = "settings-dictation"
            static let settingsAbout = "settings-about"
            static let settingsEngine = "settings-engine"
            static let settingsQuickAsk = "settings-quick-ask"
            static let settingsClaude = "settings-claude"
            static let settingsReports = "settings-reports"
            static let settingsSetup = "settings-setup"
            static let menuBar = "menu-bar"
            static let starting = "starting"
            static let notRunning = "not-running"
            static let needsUpdate = "needs-update"
            static let pairingSheet = "pairing-sheet"
            static let pairingPrompt = "pairing-prompt"
        }

        /// The two appearances, in the order the tour keeps them.
        private enum Appearance: String, CaseIterable {
            case light
            case dark

            var launchArgument: [String] { ["-appearance", rawValue] }
        }

        /// The menu bar item's own identifier (`MaxMacApp`), because its label
        /// is the status line and the tour must not look for words.
        private static let menuBarExtra = "menu-bar-extra"

        private var language: String {
            let value = ProcessInfo.processInfo.environment["MAX_E2E_TOUR_LANGUAGE"] ?? ""
            return value == "tr" ? "tr" : "en"
        }

        private var locale: String { language == "tr" ? "tr_TR" : "en_US" }

        /// The appearance the current launch runs in; every screenshot's name
        /// ends with it.
        private var appearance = Appearance.light

        override func setUpWithError() throws {
            continueAfterFailure = false
        }

        /// The pages around the seeded chat: onboarding, the chat with history,
        /// the four inspector segments, the five destinations, Settings and the menu bar.
        @MainActor
        func testChatPagesInBothAppearances() async throws {
            try requireTour("chat")
            for appearance in Appearance.allCases {
                self.appearance = appearance
                let dataDirectory = try E2EHarness.requireDataDirectory()
                captureOnboarding(dataDirectory: dataDirectory)
                captureConnectionScreens(dataDirectory: dataDirectory)
                let app = launch(dataDirectory: dataDirectory, onboardingDismissed: true)
                try await walkChatPages(in: app)
                app.terminate()
            }
        }

        /// The card, then the same card in the Approvals inspector. The pass runs
        /// against the approvals fixture with `MAX_E2E_APPROVALS=1`.
        @MainActor
        func testApprovalPagesInBothAppearances() throws {
            try requireTour("approvals")
            for appearance in Appearance.allCases {
                self.appearance = appearance
                let dataDirectory = try E2EHarness.requireDataDirectory()
                let app = launch(dataDirectory: dataDirectory, onboardingDismissed: true)
                E2EHarness.turnOnAskFirst(in: app)
                E2EHarness.startNewChat(in: app)
                E2EHarness.composer(in: app).typeText(E2EHarness.outgoingText)
                E2EHarness.activate(app.buttons[E2EHarness.ID.send].firstMatch)
                E2EHarness.assertExists(E2EHarness.ID.approvalCardTitle, in: app)
                capture(Page.approvalCard)
                openInspector(app)
                clickInspectorSegment("inspector-segment-approvals", in: app)
                // The card is on screen in the chat, so the segment
                // stands down for it and says where it is (task 265).
                E2EHarness.assertExists("approval-on-screen-note", in: app)
                capture(Page.approvalsInspector)
                app.terminate()
            }
        }

        // MARK: - The walk

        @MainActor
        private func walkChatPages(in app: XCUIApplication) async throws {
            E2EHarness.assertExists(E2EHarness.ID.composer, in: app)
            try E2EHarness.sendMessageAndAwaitReply(in: app)
            capture(Page.chat)

            app.typeKey("k", modifierFlags: .command)
            E2EHarness.assertExists("command-palette-search", in: app)
            capture(Page.commandPalette)
            app.typeKey(.escape, modifierFlags: [])
            XCTAssertTrue(
                app.textFields["command-palette-search"].waitForNonExistence(timeout: 10)
            )

            openInspector(app)
            clickInspectorSegment("inspector-segment-activity", in: app)
            E2EHarness.assertExists("inspector-schedules-summary", in: app)
            capture(Page.activityInspector)
            clickInspectorSegment("inspector-segment-live", in: app)
            capture(Page.liveInspector)
            clickInspectorSegment("inspector-segment-approvals", in: app)
            capture(Page.approvalsInspector)
            clickInspectorSegment("inspector-segment-memory", in: app)
            E2EHarness.assertExists("memory-card-soul", in: app)
            E2EHarness.assertExists("memory-card-memory", in: app)
            capture(Page.memoryInspector)
            closeInspector(app)

            // The framed pages prove themselves by their frame title
            // before the screenshot, so a page that never loaded
            // cannot pass as its own picture (steps 5 and 6).
            captureDestination("activity", Page.activity, title: "activity-page-title", in: app)
            captureDestination("feed", Page.feed, title: "feed-page-title", in: app)
            captureDestination("ideas", Page.ideas, title: "ideas-page-title", in: app)
            captureDestination("goals", Page.goals, title: "goals-page-title", in: app)
            captureDestination("schedules", Page.schedules, title: "schedules-page-title", in: app)
            // The page's one add control, the plus in its title row (task 596).
            E2EHarness.assertExists("schedules-create", in: app)

            captureSettings(in: app)
            try await capturePairingPrompt(in: app)
            captureMenuBar(in: app)
        }

        /// One rail destination: its icon must carry the selected trait, which
        /// the icon sets from the app's own selection, so the page is the one the
        /// screenshot shows.
        @MainActor
        private func captureDestination(
            _ destination: String, _ page: String, title: String, in app: XCUIApplication
        ) {
            E2EHarness.openRailDestination(destination, in: app)
            let row = app.buttons[E2EHarness.ID.rail(destination)].firstMatch
            XCTAssertTrue(
                row.waitForExistence(timeout: 10),
                "the rail icon '\(destination)' is missing"
            )
            XCTAssertTrue(
                row.isSelected,
                "the rail icon '\(destination)' is not the selected one"
            )
            E2EHarness.assertExists(title, in: app)
            capture(page)
        }

        /// Settings is a modal card (step 7): ⌘, opens it over the window,
        /// each built section is its own row with an identifier, and Esc
        /// closes it. Privacy and Skills join when the engine lists them,
        /// so the tour does not require their rows.
        @MainActor
        private func captureSettings(in app: XCUIApplication) {
            app.typeKey(",", modifierFlags: .command)
            for (section, page) in [
                ("devices", Page.settingsDevices),
                ("permissions", Page.settingsPermissions),
                ("appearance", Page.settingsAppearance),
                ("dictation", Page.settingsDictation),
                ("about", Page.settingsAbout),
                ("engine", Page.settingsEngine),
                ("quickAsk", Page.settingsQuickAsk),
                ("claude", Page.settingsClaude),
                ("reports", Page.settingsReports),
                ("setup", Page.settingsSetup),
            ] {
                let row = app.descendants(matching: .any)["settings-section-\(section)"]
                    .firstMatch
                XCTAssertTrue(
                    row.waitForExistence(timeout: 20),
                    "the Settings section '\(section)' is missing"
                )
                row.click()
                if section == "claude" {
                    XCTAssertTrue(
                        E2EHarness.element("settings-claude-model", in: app)
                            .waitForExistence(timeout: 15),
                        "Settings → Claude has no model picker"
                    )
                    E2EHarness.assertExists("settings-claude-effort", in: app)
                }
                capture(page)
                if section == "devices" {
                    capturePairingSheet(in: app)
                }
            }
            app.typeKey(.escape, modifierFlags: [])
        }

        /// The pairing sheet over Settings → Devices. The tour's maxd has
        /// no public URL, so the sheet shows its Tailscale setup state;
        /// that state is the stop until a public-URL fixture exists.
        @MainActor
        private func capturePairingSheet(in app: XCUIApplication) {
            E2EHarness.activate(app.buttons["devices-pair-iphone"].firstMatch)
            E2EHarness.assertExists("pairing-needs-tailscale", in: app)
            capture(Page.pairingSheet)
            E2EHarness.activate(app.buttons["pairing-sheet-done"].firstMatch)
            XCTAssertTrue(
                E2EHarness.element("pairing-needs-tailscale", in: app)
                    .waitForNonExistence(timeout: 10),
                "the pairing sheet stayed up after Done"
            )
        }

        /// The pairing prompt: a code exchanged over the local API, as the
        /// phone does (`PairingAPI`), brings the panel up; the tour answers
        /// Don't pair, so no device is left paired in the fixture. The
        /// script gives maxd and the runner the pairing windows
        /// (`MAX_PAIRING_CODE_SECONDS` / `MAX_PAIRING_CONFIRM_SECONDS`).
        @MainActor
        private func capturePairingPrompt(in app: XCUIApplication) async throws {
            let api = try PairingAPI()
            let code = try await api.createCode()
            let status = try await api.exchange(code: code.code, deviceName: "Tour iPhone")
            XCTAssertEqual(status, 200, "exchange of a fresh code failed")
            E2EHarness.assertExists("pairing-prompt-title", in: app)
            capture(Page.pairingPrompt)
            let deny = app.buttons["pairing-prompt-deny"].firstMatch
            let hittable = XCTNSPredicateExpectation(
                predicate: NSPredicate(format: "isHittable == true AND isEnabled == true"),
                object: deny
            )
            XCTAssertEqual(
                XCTWaiter().wait(for: [hittable], timeout: 10), .completed,
                "the pairing prompt's Don't pair never became clickable"
            )
            E2EHarness.activate(deny)
            XCTAssertTrue(
                E2EHarness.element("pairing-prompt-title", in: app)
                    .waitForNonExistence(timeout: 15),
                "the pairing prompt stayed up after Don't pair"
            )
        }

        /// The menu bar panel: the app's own status item, found by identifier,
        /// opens the panel that holds the kill switch.
        @MainActor
        private func captureMenuBar(in app: XCUIApplication) {
            let item = app.statusItems[Self.menuBarExtra].firstMatch
            XCTAssertTrue(
                item.waitForExistence(timeout: 20),
                "the menu bar item '\(Self.menuBarExtra)' is missing"
            )
            item.click()
            E2EHarness.assertExists("menu-bar-report-problem", in: app)
            capture(Page.menuBar)
            app.typeKey(.escape, modifierFlags: [])
        }

        // MARK: - Launching and capturing

        /// The app in the tour's language and the current appearance, without the
        /// windows of an earlier launch. `onboardingDismissed` false leaves the
        /// first-launch window to open, which is the tour's first stop.
        /// `tourConnection` pins one connection screen through the test-mode
        /// fixture (`MAX_TOUR_CONNECTION`) instead of connecting.
        @MainActor
        private func launch(
            dataDirectory: String, onboardingDismissed: Bool, tourConnection: String? = nil
        ) -> XCUIApplication {
            let app = XCUIApplication()
            E2EHarness.pointAtTestMaxd(app, dataDirectory: dataDirectory)
            if let tourConnection {
                app.launchEnvironment["MAX_TEST_MODE"] = "1"
                app.launchEnvironment["MAX_TOUR_CONNECTION"] = tourConnection
            }
            app.launchArguments += [
                "-AppleLanguages", "(\(language))",
                "-AppleLocale", locale,
                "-ApplePersistenceIgnoreState", "YES",
            ] + appearance.launchArgument
            if onboardingDismissed {
                app.launchArguments += ["-onboardingDismissed", "YES"]
            }
            app.launch()
            return app
        }

        /// The first-launch window on its own, before the pages: the tour's
        /// launch leaves the saved state alone, so the window is the app's.
        @MainActor
        private func captureOnboarding(dataDirectory: String) {
            let app = launch(dataDirectory: dataDirectory, onboardingDismissed: false)
            let window = app.windows.matching(
                NSPredicate(format: "identifier BEGINSWITH 'onboarding'")
            ).firstMatch
            XCTAssertTrue(
                window.waitForExistence(timeout: 20),
                "the onboarding window did not open. Accessibility tree:\n\(app.debugDescription)"
            )
            capture(Page.onboarding)
            app.terminate()
        }

        /// The three connection screens, one launch each, pinned by the
        /// test-mode fixture. Identifiers only: each screen's own, the
        /// sleeping avatar on not-running alone, and the Try again action
        /// where one is offered.
        @MainActor
        private func captureConnectionScreens(dataDirectory: String) {
            for (fixture, page, identifier) in [
                ("starting", Page.starting, "engine-starting"),
                ("not-running", Page.notRunning, "engine-not-running"),
                ("needs-update", Page.needsUpdate, "engine-needs-update"),
            ] {
                let app = launch(
                    dataDirectory: dataDirectory, onboardingDismissed: true,
                    tourConnection: fixture
                )
                E2EHarness.assertExists(identifier, in: app)
                if fixture == "not-running" {
                    E2EHarness.assertExists("state-avatar", in: app)
                } else {
                    XCTAssertFalse(
                        E2EHarness.element("state-avatar", in: app).exists,
                        "the \(fixture) screen shows the avatar; only not-running may"
                    )
                }
                if fixture != "starting" {
                    XCTAssertTrue(
                        app.buttons[E2EHarness.ID.stateAction].firstMatch
                            .waitForExistence(timeout: 10),
                        "the \(fixture) screen has no Try again action"
                    )
                }
                capture(page)
                app.terminate()
            }
        }

        @MainActor
        private func openInspector(_ app: XCUIApplication) {
            let show = app.buttons[E2EHarness.ID.showInspector].firstMatch
            XCTAssertTrue(show.waitForExistence(timeout: 10), "no inspector toggle")
            show.click()
        }

        /// The floating toggle's other identifier while the inspector is open
        /// (`MacFloatingPill` sets one or the other).
        @MainActor
        private func closeInspector(_ app: XCUIApplication) {
            let hide = app.buttons["inspector-hide"].firstMatch
            XCTAssertTrue(hide.waitForExistence(timeout: 10), "no inspector close toggle")
            hide.click()
        }

        @MainActor
        private func clickInspectorSegment(_ identifier: String, in app: XCUIApplication) {
            let segment = app.buttons[identifier].firstMatch
            XCTAssertTrue(
                segment.waitForExistence(timeout: 10),
                "the inspector segment '\(identifier)' is missing"
            )
            segment.click()
        }

        /// One screenshot of the whole screen, named after the page, the
        /// appearance and the language, kept whatever the test's outcome.
        @MainActor
        private func capture(_ page: String) {
            let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            attachment.name = "\(page)-\(appearance.rawValue)-\(language)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }

        /// The pass this run is for; a plain `xcodebuild test` skips the tour, so
        /// the shared chat phase stays as it was.
        private func requireTour(_ pass: String) throws {
            let value = ProcessInfo.processInfo.environment["MAX_E2E_TOUR"] ?? ""
            guard value == pass else {
                throw XCTSkip(
                    "MAX_E2E_TOUR is '\(value)', not '\(pass)'; "
                        + "apps/scripts/mac-screen-tour.sh runs the tour."
                )
            }
        }
    }
#endif
