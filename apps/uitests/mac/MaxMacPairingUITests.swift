import Foundation
import XCTest

/// Mac pairing and settings end-to-end flows against a real local maxd
/// (task 103, slice 4).
///
/// Pairing drives the real Settings → Devices sheet and the floating
/// pairing panel: the test creates the code through the local API and
/// exchanges it with URLSession, exactly as the phone does, because no
/// iPhone is attached. The engine timeouts come from the runner
/// (`MAX_PAIRING_CODE_SECONDS`, `MAX_PAIRING_CONFIRM_SECONDS`), short in
/// the pairing phase so the expired-code flow does not wait five minutes.
/// Settings switches Appearance through its mode rows and the app language
/// through launch arguments, and proves the chat still routes afterwards.
///
/// Guarded by `MAX_E2E_PAIRING=1`: the pairing phase in run-ui-tests.sh
/// starts a fresh maxd for this class, so one-time codes and revoked
/// devices never leak into the shared chat phase. Without the flag every
/// test skips.
final class MaxMacPairingUITests: XCTestCase {

    /// The device name the tests pair as, so the panel title, the row and
    /// the revoke button all match it verbatim.
    private static let deviceName = "E2E iPhone"

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    // MARK: - Pairing

    /// The pairing sheet with no public URL shows the Tailscale setup
    /// text instead of a QR code (the e2e maxd has no MAX_PUBLIC_URL).
    @MainActor
    func testPairingSheetShowsTailscaleSetupText() throws {
        _ = try requirePairingPhase()
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        openSettings(in: app)
        openPairingSheet(in: app)
        XCTAssertTrue(
            app.staticTexts["Önce bu Mac'te Tailscale'i kurun."].waitForExistence(timeout: 10),
            "pairing sheet did not show the Tailscale setup text"
        )
        E2EHarness.activate(app.buttons["Bitti"])
    }

    /// Pair through the panel, then revoke from the Devices list: the
    /// device appears after Pair and is gone after the confirmation.
    @MainActor
    func testPairAndRevokeDevice() async throws {
        let api = try requirePairingPhase()
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        openSettings(in: app)
        openPairingSheet(in: app)
        XCTAssertTrue(
            app.staticTexts["Önce bu Mac'te Tailscale'i kurun."].waitForExistence(timeout: 10),
            "pairing sheet did not show the Tailscale setup text"
        )

        let code = try await api.createCode()
        let status = try await api.exchange(code: code.code, deviceName: Self.deviceName)
        XCTAssertEqual(status, 200, "exchange of a fresh code failed")
        answerPanel(deviceName: Self.deviceName, allow: true, in: app)

        E2EHarness.activate(app.buttons["Bitti"])
        assertDeviceRow(Self.deviceName, present: true, in: app)
        let listed = try await api.devices()
        XCTAssertTrue(
            listed.contains { $0.name == Self.deviceName },
            "paired device is not in GET /v1/devices"
        )
        revokeDevice(named: Self.deviceName, in: app)
        assertDeviceRow(Self.deviceName, present: false, in: app)
        let remaining = try await api.devices()
        XCTAssertFalse(
            remaining.contains { $0.name == Self.deviceName },
            "revoked device is still in GET /v1/devices"
        )
    }

    /// Don't pair leaves the device revoked: no pending row, no device.
    @MainActor
    func testDontPairLeavesDeviceRevoked() async throws {
        let api = try requirePairingPhase()
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        let code = try await api.createCode()
        let status = try await api.exchange(code: code.code, deviceName: Self.deviceName)
        XCTAssertEqual(status, 200, "exchange of a fresh code failed")
        answerPanel(deviceName: Self.deviceName, allow: false, in: app)

        let pending = try await api.pending()
        XCTAssertTrue(pending.isEmpty, "declined device is still pending")
        let listed = try await api.devices()
        XCTAssertFalse(
            listed.contains { $0.name == Self.deviceName },
            "declined device is in GET /v1/devices"
        )
    }

    /// A code past its expiry is refused, with nothing left pending.
    /// No app launch: the flow is API-only, the engine decides it.
    @MainActor
    func testExpiredCodeIsRefused() async throws {
        let api = try requirePairingPhase()
        let code = try await api.createCode()
        XCTAssertEqual(
            code.expiresAt.timeIntervalSinceNow, api.codeSeconds, accuracy: 3,
            "the code expiry does not follow MAX_PAIRING_CODE_SECONDS"
        )
        try await Task.sleep(for: .milliseconds(Int((api.codeSeconds + 1.5) * 1000)))
        let status = try await api.exchange(code: code.code, deviceName: Self.deviceName)
        XCTAssertEqual(status, 400, "expired code was not refused")
        let pending = try await api.pending()
        XCTAssertTrue(pending.isEmpty, "expired code left a pending device")
    }

    // MARK: - Settings

    /// Switching Appearance (System, Light, Dark) keeps the chat working:
    /// after each switch a message is sent and a new scripted reply lands.
    @MainActor
    func testAppearanceSwitchKeepsChatWorking() throws {
        _ = try requirePairingPhase()
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        for (choice, message) in [
            ("Açık", "E2E açık"), ("Koyu", "E2E koyu"), ("Sistem", "E2E sistem"),
        ] {
            openSettings(in: app)
            let segment = appearanceSegment(choice, in: app)
            XCTAssertTrue(
                segment.waitForExistence(timeout: 10),
                "appearance mode row '\(choice)' not found"
            )
            E2EHarness.activate(segment)
            waitForSelected(segment, timeout: 5)
            closeSettings(in: app)
            XCTAssertTrue(
                E2EHarness.composer(in: app).waitForExistence(timeout: 10),
                "composer did not return after switching to \(choice)"
            )
            sendMessageAndAwaitNewReply(message, in: app)
        }
    }

    /// The app launched in English shows the English composer; relaunched
    /// in Turkish through launch arguments, the chat still routes: a
    /// message is sent and the scripted reply lands.
    @MainActor
    func testTurkishLaunchArgumentsKeepRoutingWorking() throws {
        _ = try requirePairingPhase()
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let english = launch(language: "en", locale: "en_US", dataDirectory: dataDirectory)
        XCTAssertTrue(
            composer(labeled: "Message", in: english).waitForExistence(timeout: 20),
            "English composer did not appear"
        )
        XCTAssertTrue(
            english.staticTexts["Chat"].waitForExistence(timeout: 5),
            "English sidebar did not show 'Chat'"
        )
        english.terminate()

        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "Turkish composer did not appear after relaunch"
        )
        E2EHarness.sendMessageAndAwaitReply(in: app)
    }

    // MARK: - Phase guard and navigation

    /// Skips unless the pairing phase is running, and hands back the API
    /// client for that phase's maxd.
    @MainActor
    private func requirePairingPhase() throws -> PairingAPI {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_PAIRING"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_PAIRING is not 1; the pairing phase did not start a maxd for this class."
        )
        return try PairingAPI()
    }

    /// Opens the Settings window with its standard shortcut and selects
    /// the Appearance section. The window remembers the last section, so
    /// an earlier test that left it on Devices must not decide where this
    /// one starts.
    @MainActor
    private func openSettings(in app: XCUIApplication) {
        app.typeKey(",", modifierFlags: .command)
        selectSettingsSection("appearance", in: app)
        XCTAssertTrue(
            app.descendants(matching: .any)["appearance-settings"].waitForExistence(timeout: 10),
            "Settings did not show the Appearance section"
        )
    }

    /// Clicks the Settings sidebar row for `section` (its raw value).
    @MainActor
    private func selectSettingsSection(_ section: String, in app: XCUIApplication) {
        let row = app.descendants(matching: .any)["settings-section-\(section)"].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "Settings sidebar has no '\(section)' section"
        )
        E2EHarness.activate(row)
    }

    /// Closes the Settings window with its standard shortcut.
    @MainActor
    private func closeSettings(in app: XCUIApplication) {
        app.typeKey("w", modifierFlags: .command)
    }

    /// Opens the pairing sheet from Settings → Devices.
    @MainActor
    private func openPairingSheet(in app: XCUIApplication) {
        selectSettingsSection("devices", in: app)
        let pairButton = app.buttons["iPhone eşleştir…"]
        XCTAssertTrue(
            pairButton.waitForExistence(timeout: 15),
            "Settings → Devices did not show 'iPhone eşleştir…'"
        )
        E2EHarness.activate(pairButton)
    }

    /// Answers the floating pairing panel for `deviceName`, then waits
    /// for the question to go away.
    @MainActor
    private func answerPanel(deviceName: String, allow: Bool, in app: XCUIApplication) {
        let title = "“\(deviceName)” eşleştirilsin mi?"
        XCTAssertTrue(
            app.staticTexts[title].waitForExistence(timeout: 20),
            "pairing panel did not ask about '\(deviceName)'"
        )
        let button = app.buttons[allow ? "Eşleştir" : "Eşleştirme"]
        XCTAssertTrue(
            button.waitForExistence(timeout: 5),
            "pairing panel has no '\(allow ? "Eşleştir" : "Eşleştirme")' button"
        )
        waitForEnabled(button, timeout: 10)
        E2EHarness.activate(button)
        waitForDisappearance(of: app.staticTexts[title], timeout: 15)
    }

    /// Revokes `name` from its row's options menu and confirms the dialog.
    @MainActor
    private func revokeDevice(named name: String, in app: XCUIApplication) {
        let options = app.menuButtons["\(name) için seçenekler"]
        XCTAssertTrue(
            options.waitForExistence(timeout: 10),
            "Devices list has no options menu for '\(name)'"
        )
        E2EHarness.activate(options)
        let revoke = app.menuItems["Eşleştirmeyi kaldır…"]
        XCTAssertTrue(
            revoke.waitForExistence(timeout: 5),
            "the options menu for '\(name)' has no 'Eşleştirmeyi kaldır…' item"
        )
        E2EHarness.activate(revoke)
        let dialogTitle = "“\(name)” için eşleştirme kaldırılsın mı?"
        XCTAssertTrue(
            app.staticTexts[dialogTitle].waitForExistence(timeout: 10),
            "revoke confirmation did not appear"
        )
        let confirm = app.sheets.firstMatch.buttons["Eşleştirmeyi kaldır"]
        XCTAssertTrue(
            confirm.waitForExistence(timeout: 5),
            "revoke confirmation has no 'Eşleştirmeyi kaldır' button"
        )
        E2EHarness.activate(confirm)
    }

    /// The Devices row for `name` is (or is not) on screen, waiting for
    /// the list to settle either way.
    @MainActor
    private func assertDeviceRow(_ name: String, present: Bool, in app: XCUIApplication) {
        let row = E2EHarness.element(containingLabel: name, in: app)
        if present {
            XCTAssertTrue(
                row.waitForExistence(timeout: 15),
                "Devices list did not show '\(name)'"
            )
        } else {
            waitForDisappearance(of: row, timeout: 15)
        }
    }

    /// The Mode row for `choice` in the Appearance section. "Sistem" also
    /// labels the avatar-background swatch above the mode rows, so the
    /// last matching button is the mode row.
    @MainActor
    private func appearanceSegment(_ choice: String, in app: XCUIApplication) -> XCUIElement {
        let matches = app.buttons.matching(NSPredicate(format: "label == %@", choice))
        return matches.element(boundBy: max(matches.count - 1, 0))
    }

    /// Launches the app as `E2EHarness.launch` does, but in `language`:
    /// `-AppleLanguages` and `-AppleLocale` are the app-language switch.
    @MainActor
    private func launch(language: String, locale: String, dataDirectory: String) -> XCUIApplication {
        let app = XCUIApplication()
        E2EHarness.pointAtTestMaxd(app, dataDirectory: dataDirectory)
        app.launchArguments += [
            "-AppleLanguages", "(\(language))",
            "-AppleLocale", locale,
            "-onboardingDismissed", "YES",
        ]
        app.launch()
        return app
    }

    /// The composer field by its label, as `E2EHarness.composer` but for
    /// a language other than the harness's Turkish.
    @MainActor
    private func composer(labeled label: String, in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(
            format: "label == %@ AND (elementType == %d OR elementType == %d)",
            label,
            Int(XCUIElement.ElementType.textField.rawValue),
            Int(XCUIElement.ElementType.textView.rawValue)
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// Types `message`, sends it, and waits for one more element carrying
    /// the scripted reply than before the send, so a stale bubble from an
    /// earlier send cannot satisfy the wait.
    @MainActor
    private func sendMessageAndAwaitNewReply(_ message: String, in app: XCUIApplication) {
        let predicate = NSPredicate(format: "label CONTAINS %@", E2EHarness.expectedReplyText)
        let matching = app.descendants(matching: .any).matching(predicate)
        let before = matching.count
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 20), "composer did not appear")
        E2EHarness.activate(composer)
        composer.typeText(message)
        let send = app.buttons[E2EHarness.Label.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
        let deadline = Date().addingTimeInterval(20)
        while Date() < deadline {
            if matching.count > before {
                return
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        XCTFail("no new scripted reply appeared after sending '\(message)'")
    }

    // MARK: - Small waits

    /// Polls until `element` is enabled, so the panel's one-second arm
    /// delay cannot swallow a click meant for the previous device.
    @MainActor
    private func waitForEnabled(_ element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if element.isEnabled {
                return
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTFail("element '\(element.label)' never became enabled")
    }

    /// Polls until the segment is the chosen one. A macOS segmented control
    /// exposes each segment as a radio button whose value is 1 when chosen;
    /// a plain button reports it through `isSelected`.
    @MainActor
    private func waitForSelected(_ element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let value = element.value as? NSNumber, element.elementType == .radioButton {
                if value.intValue == 1 { return }
            } else if element.isSelected {
                return
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTFail("'\(element.label)' was not selected after the tap:\n\(element.debugDescription)")
    }

    /// Polls until `element` is gone, so a panel or row that lingers fails
    /// instead of passing on a stale query.
    @MainActor
    private func waitForDisappearance(of element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if !element.exists {
                return
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        XCTFail("element '\(element.label)' was still on screen after \(timeout)s")
    }
}
