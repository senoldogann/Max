import XCTest

/// Shared launch and query helpers for the Max UI tests (task 91, slice 2).
///
/// The tests drive the real app against a real local maxd whose provider is
/// the scripted one from slice 1. The runner passes the maxd data directory
/// through the test process environment (`TEST_RUNNER_MAX_DATA_DIR` under
/// `xcodebuild`, see `apps/uitests/README.md`); the harness forwards it to
/// the app through `launchEnvironment`, which is how the app finds the
/// local device token file. No Keychain and no pairing are involved.
///
/// Without `MAX_DATA_DIR` every test skips instead of failing, so a plain
/// local `xcodebuild test` with no maxd running stays green.
@MainActor
enum E2EHarness {

    /// Turkish labels the tests look for. Each one is the `tr` value of a
    /// string that already ships in a String Catalog; the English key is in
    /// the comment so a catalog rename is easy to trace.
    enum Label {
        /// Composer field, MaxKit "Message".
        static let composer = "Mesaj"
        /// Composer send button, MaxKit "Send".
        static let send = "Gönder"
        /// iOS tab chat destination and the chat activity rows name, "Chat".
        static let mainChat = "Ana sohbet"
        /// Mac sidebar chat destination, "sidebar.chat".
        static let sidebarChat = "Sohbet"
        /// Sidebar activity destination, "Activity".
        static let activity = "Etkinlik"
        /// Activity toolbar button, MaxKit "Refresh".
        static let refresh = "Yenile"
        /// Activity empty state title, MaxKit "No activity yet".
        static let activityEmpty = "Henüz etkinlik yok"
        /// Approvals panel section for pending approvals, "Waiting for you".
        static let waitingForYou = "Seni bekliyor"
        /// Approvals panel allow button, "Allow".
        static let allow = "İzin ver"
        /// Read-only history line, MaxKit "Can’t reach Max on your Mac. …".
        static let notReachable = "Max’e ulaşılamıyor"
        /// Composer mic button when idle, "Record a voice message".
        static let record = "Sesli mesaj kaydet"
        /// Approvals inspector segment (Mac) and profile segment (iOS), "Approvals".
        static let approvals = "Onaylar"
        /// Mac toolbar inspector toggle while the inspector is closed, "Show panel".
        static let showPanel = "Paneli göster"
        /// Profile button, "Open the profile".
        static let openProfile = "Profili aç"
        /// Profile close button, "Close the profile".
        static let closeProfile = "Profili kapat"
        /// Drawer button, "Open the menu".
        static let openMenu = "Menüyü aç"
        /// Drawer new-chat button, "Start a new chat".
        static let startNewChat = "Yeni sohbet başlat"
    }

    /// The reply `apps/uitests/fixtures/chat-reply.json` scripts. Keep the
    /// two in step, or override per run with `MAX_E2E_REPLY_TEXT`.
    static let defaultReplyText = "E2E yanıtı: scripted provider çalışıyor."

    /// The outgoing message the chat tests type.
    static let outgoingText = "E2E merhaba"

    /// The maxd data directory, or a skip when the runner did not pass one.
    static func requireDataDirectory() throws -> String {
        let value = ProcessInfo.processInfo.environment["MAX_DATA_DIR"] ?? ""
        guard !value.isEmpty else {
            throw XCTSkip(
                "MAX_DATA_DIR is not set; start maxd with apps/scripts/e2e-maxd.sh "
                    + "and pass TEST_RUNNER_MAX_DATA_DIR to xcodebuild (see apps/uitests/README.md)."
            )
        }
        return value
    }

    /// The test maxd's loopback URL: port 8770, or `MAX_PORT` when the runner
    /// moved its maxd beside a running one (`TEST_RUNNER_MAX_PORT`).
    nonisolated static var engineURL: URL {
        let port = ProcessInfo.processInfo.environment["MAX_PORT"] ?? ""
        return URL(string: "http://127.0.0.1:\(port.isEmpty ? "8770" : port)")!
    }

    /// The reply text to wait for: the runner's override, else the fixture's.
    static var expectedReplyText: String {
        let override = ProcessInfo.processInfo.environment["MAX_E2E_REPLY_TEXT"] ?? ""
        return override.isEmpty ? defaultReplyText : override
    }

    /// Launches the app under test in Turkish against the given maxd.
    ///
    /// `-onboardingDismissed YES` keeps the Mac first-launch window closed;
    /// it is the same `UserDefaults` key the onboarding launcher reads.
    /// With `dark`, `-appearance dark` pins the app's own appearance mode
    /// (the legacy defaults key `AppearanceSettingsStore` migrates into
    /// its settings on first launch), so the variant does not depend on
    /// the simulator or system appearance.
    static func launch(dataDirectory: String, dark: Bool = false) -> XCUIApplication {
        let app = XCUIApplication()
        pointAtTestMaxd(app, dataDirectory: dataDirectory)
        app.launchArguments += [
            "-AppleLanguages", "(tr)",
            "-AppleLocale", "tr_TR",
            "-onboardingDismissed", "YES",
        ]
        if dark {
            app.launchArguments += ["-appearance", "dark"]
        }
        app.launch()
        return app
    }

    /// Points the app at the test maxd: its data directory for the token
    /// file and, when the runner moved it, its port.
    static func pointAtTestMaxd(_ app: XCUIApplication, dataDirectory: String) {
        app.launchEnvironment["MAX_DATA_DIR"] = dataDirectory
        let port = ProcessInfo.processInfo.environment["MAX_PORT"] ?? ""
        if !port.isEmpty {
            app.launchEnvironment["MAX_PORT"] = port
        }
    }

    /// Clicks on macOS, taps on iOS: the one interaction that differs.
    static func activate(_ element: XCUIElement) {
        #if os(macOS)
            element.click()
        #else
            element.tap()
        #endif
    }

    #if os(macOS)
        /// Clicks a Mac sidebar destination by its Turkish title. Each row
        /// is a plain button labelled with its title (`MacDestinationRow`).
        static func openSidebarDestination(_ title: String, in app: XCUIApplication) {
            let row = app.buttons.matching(NSPredicate(format: "label == %@", title)).firstMatch
            XCTAssertTrue(
                row.waitForExistence(timeout: 10),
                "sidebar row '\(title)' not found. Accessibility tree:\n\(app.debugDescription)"
            )
            activate(row)
        }
    #endif

    /// Starts a new chat, so a test never lands in the chat an earlier test
    /// left behind (the app reopens the newest chat with messages).
    static func startNewChat(in app: XCUIApplication) {
        #if os(macOS)
            app.typeKey("n", modifierFlags: .command)
        #else
            let menu = app.buttons[Label.openMenu].firstMatch
            XCTAssertTrue(menu.waitForExistence(timeout: 20), "no menu button")
            activate(menu)
            let newChat = app.buttons[Label.startNewChat].firstMatch
            XCTAssertTrue(newChat.waitForExistence(timeout: 10), "no new chat button")
            activate(newChat)
        #endif
    }

    /// Turns on "Ask before risky actions" in a new chat through its
    /// switch, as the owner would: the iOS profile's Approvals segment, or
    /// the Mac's Approvals inspector. A new chat has no conversation until
    /// this tap or the first send creates one, so an API-made empty chat
    /// would never open (task 133). Waits until maxd has the mode.
    static func turnOnAskFirst(in app: XCUIApplication) {
        startNewChat(in: app)
        #if os(macOS)
            let opener = app.buttons[Label.showPanel].firstMatch
        #else
            let opener = app.buttons[Label.openProfile].firstMatch
        #endif
        XCTAssertTrue(opener.waitForExistence(timeout: 20), "no way to the approvals switch")
        activate(opener)
        let segment = app.buttons[Label.approvals].firstMatch
        XCTAssertTrue(segment.waitForExistence(timeout: 10), "no Approvals segment")
        activate(segment)
        let toggle = app.descendants(matching: .any)["ask-first-switch"].firstMatch
        XCTAssertTrue(
            toggle.waitForExistence(timeout: 10),
            "no ask-first switch. Accessibility tree:\n\(app.debugDescription)"
        )
        let enabled = NSPredicate(format: "isEnabled == true")
        let ready = XCTNSPredicateExpectation(predicate: enabled, object: toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 20), .completed, "switch stayed disabled")
        activate(toggle)
        let on = NSPredicate { element, _ in
            let value = (element as? XCUIElement)?.value
            return (value as? String) == "1" || (value as? NSNumber)?.intValue == 1
        }
        let switched = XCTNSPredicateExpectation(predicate: on, object: toggle)
        XCTAssertEqual(
            XCTWaiter.wait(for: [switched], timeout: 15), .completed,
            "ask-first switch did not turn on. Accessibility tree:\n\(app.debugDescription)"
        )
        #if os(iOS)
            activate(app.buttons[Label.closeProfile].firstMatch)
        #endif
    }

    /// The composer field. A vertical-axis `TextField` surfaces as a text
    /// field or a text view depending on platform, so match either by label.
    static func composer(in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(
            format: "label == %@ AND (elementType == %d OR elementType == %d)",
            Label.composer,
            Int(XCUIElement.ElementType.textField.rawValue),
            Int(XCUIElement.ElementType.textView.rawValue)
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The text typed into the composer. An empty iOS text field reports
    /// its placeholder as its value (CI run of the recover test on the
    /// iOS Simulator), so a value equal to the placeholder reads as empty.
    static func composerText(in app: XCUIApplication) -> String {
        let field = composer(in: app)
        let value = field.value as? String ?? ""
        return value == field.placeholderValue || value == Label.composer ? "" : value
    }

    /// The first element whose accessibility label contains `text`.
    ///
    /// Message bubbles label themselves with their text (assistant bubbles
    /// verbatim), and activity rows label themselves with a sentence that
    /// contains their detail, so a contains-match is the robust query.
    static func element(containingLabel text: String, in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(format: "label CONTAINS %@", text)
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The first non-button element whose accessibility label (or, for a
    /// static text, value) contains `text`.
    ///
    /// Sidebar and menu rows are buttons that preview a chat's last reply, so
    /// a chat from an earlier test in the same phase would otherwise satisfy a
    /// lookup meant for the open transcript.
    static func transcriptElement(containingLabel text: String, in app: XCUIApplication) -> XCUIElement {
        // The Mac exposes a card's text as a static text's value and iOS as
        // the label. Only static texts are matched by value: other elements
        // can carry a number there.
        let predicate = NSPredicate(
            format: "(label CONTAINS %@ OR (elementType == %d AND value CONTAINS %@)) AND elementType != %d",
            text, XCUIElement.ElementType.staticText.rawValue, text, XCUIElement.ElementType.button.rawValue
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The cached-history line under the composer. The Mac caption carries
    /// its text as the value and the iOS one as the label (Simulator run
    /// of the recover test), so match either; no sidebar row in this
    /// phase can hold it.
    static func notReachableElement(in app: XCUIApplication) -> XCUIElement {
        app.staticTexts
            .matching(
                NSPredicate(
                    format: "label CONTAINS %@ OR value CONTAINS %@",
                    Label.notReachable, Label.notReachable
                )
            ).firstMatch
    }

    /// POSTs one signal to the script's listener: run-ui-tests.sh serves
    /// POST /signal/<name> on 127.0.0.1:8772 and writes the signal file
    /// the script waits for. The test runner is sandboxed and cannot
    /// write the file itself (CI on #133: NSCocoaErrorDomain 513), so the
    /// test signals over HTTP; the listener answers 2xx only for an
    /// expected name. The test process runs on the Mac host on both
    /// platforms, so the loopback address reaches the listener from the
    /// iOS runner too; only the app under test runs in the Simulator.
    static func postSignal(_ name: String) async throws {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8772/signal/\(name)")!)
        request.httpMethod = "POST"
        let (_, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        XCTAssertTrue(
            (200..<300).contains(status), "signal listener answered \(status) for '\(name)'"
        )
    }

    /// Waits until the restarted e2e maxd answers its public health route.
    /// The script starts maxd only after the restart signal, and a cold
    /// `uv run` on a CI runner took 11 s (CI on #140), so the app's own
    /// recovery budget is measured from the moment maxd is up, not from
    /// the signal.
    static func awaitMaxdUp(timeout: TimeInterval) async throws {
        let health = engineURL.appendingPathComponent("v1/health")
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let (_, response) = try? await URLSession.shared.data(from: health),
                (response as? HTTPURLResponse)?.statusCode == 200
            {
                return
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        XCTFail("the restarted maxd did not answer /v1/health within \(Int(timeout)) s")
    }

    /// Types `outgoingText` into the composer, sends it, and waits for the
    /// scripted reply to appear. Shared by the Mac and iOS chat tests.
    static func sendMessageAndAwaitReply(in app: XCUIApplication) {
        let composer = composer(in: app)
        XCTAssertTrue(
            composer.waitForExistence(timeout: 20),
            "composer '\(Label.composer)' did not appear; is maxd running on the "
                + "MAX_DATA_DIR the runner passed?"
        )
        activate(composer)
        composer.typeText(outgoingText)

        let send = app.buttons[Label.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button '\(Label.send)' missing")
        activate(send)

        let reply = element(containingLabel: expectedReplyText, in: app)
        XCTAssertTrue(
            reply.waitForExistence(timeout: 20),
            "scripted reply '\(expectedReplyText)' did not appear"
        )
    }
}
