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

    /// The device name the tests pair as, so the panel title and the row
    /// name it verbatim.
    private static let deviceName = "E2E iPhone"

    /// Identifiers of the pairing and Devices controls (`MacPairingSheet`,
    /// `PairingPromptPanel`, `MacDevicesView`, `AppearanceSettingsScreen`).
    private enum ID {
        static let needsTailscale = "pairing-needs-tailscale"
        static let sheetDone = "pairing-sheet-done"
        static let sheetNewCode = "pairing-sheet-new-code"
        static let pairIPhone = "devices-pair-iphone"
        static let promptTitle = "pairing-prompt-title"
        static let promptAllow = "pairing-prompt-allow"
        static let promptDeny = "pairing-prompt-deny"
        static let revoke = "device-revoke"
        static let revokeConfirm = "device-revoke-confirm"
        static func deviceOptions(_ deviceID: Int) -> String { "device-options-\(deviceID)" }
        static func appearanceMode(_ mode: String) -> String { "appearance-mode-\(mode)" }
    }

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
        try openSettings(in: app)
        openPairingSheet(in: app)
        XCTAssertTrue(
            E2EHarness.element(ID.needsTailscale, in: app).waitForExistence(timeout: 10),
            "pairing sheet did not show the Tailscale setup text"
        )
        // No address a phone could reach, so no fresh code to ask for.
        let newCode = app.buttons[ID.sheetNewCode].firstMatch
        XCTAssertTrue(newCode.waitForExistence(timeout: 5), "pairing sheet has no New code")
        XCTAssertFalse(newCode.isEnabled, "New code is enabled without a Tailscale address")
        E2EHarness.activate(app.buttons[ID.sheetDone])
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
        try openSettings(in: app)
        openPairingSheet(in: app)
        XCTAssertTrue(
            E2EHarness.element(ID.needsTailscale, in: app).waitForExistence(timeout: 10),
            "pairing sheet did not show the Tailscale setup text"
        )

        let code = try await api.createCode()
        let status = try await api.exchange(code: code.code, deviceName: Self.deviceName)
        XCTAssertEqual(status, 200, "exchange of a fresh code failed")
        answerPanel(deviceName: Self.deviceName, allow: true, in: app)

        E2EHarness.activate(app.buttons[ID.sheetDone])
        assertDeviceRow(Self.deviceName, present: true, in: app)
        let listed = try await api.devices()
        let paired = try XCTUnwrap(
            listed.first { $0.name == Self.deviceName },
            "paired device is not in GET /v1/devices"
        )
        revokeDevice(id: paired.id, in: app)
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
            ("light", "E2E light"), ("dark", "E2E dark"), ("system", "E2E system"),
        ] {
            try openSettings(in: app)
            let segment = app.buttons[ID.appearanceMode(choice)].firstMatch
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

    /// The app launched in English names its composer and its rail
    /// chat row in English; relaunched in Turkish through launch arguments,
    /// the chat still routes: a message is sent and the scripted reply
    /// lands. The controls are found by identifier; the English words are
    /// what this test checks, so they are read off the found controls.
    @MainActor
    func testTurkishLaunchArgumentsKeepRoutingWorking() throws {
        _ = try requirePairingPhase()
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let english = launch(language: "en", locale: "en_US", dataDirectory: dataDirectory)
        let englishComposer = E2EHarness.composer(in: english)
        XCTAssertTrue(englishComposer.waitForExistence(timeout: 20), "composer did not appear")
        XCTAssertEqual(englishComposer.label, "Message", "the composer is not named in English")
        let chatRow = english.buttons[E2EHarness.ID.rail("chat")].firstMatch
        XCTAssertTrue(chatRow.waitForExistence(timeout: 5), "no rail chat icon")
        XCTAssertEqual(chatRow.label, "Chat", "the rail chat icon is not named in English")
        english.terminate()

        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let turkishComposer = E2EHarness.composer(in: app)
        XCTAssertTrue(
            turkishComposer.waitForExistence(timeout: 20),
            "Turkish composer did not appear after relaunch"
        )
        XCTAssertEqual(turkishComposer.label, "Mesaj", "the composer is not named in Turkish")
        try E2EHarness.sendMessageAndAwaitReply(in: app)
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

    /// Opens the Settings window from the icon at the foot of the rail and
    /// selects the Appearance section. The window remembers the last section,
    /// so an earlier test that left it on Devices must not decide where this
    /// one starts.
    @MainActor
    private func openSettings(in app: XCUIApplication) throws {
        try E2EHarness.openSettings(in: app)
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
        let pairButton = app.buttons[ID.pairIPhone]
        XCTAssertTrue(
            pairButton.waitForExistence(timeout: 15),
            "Settings → Devices did not show 'Pair an iPhone…'"
        )
        E2EHarness.activate(pairButton)
    }

    /// Answers the floating pairing panel for `deviceName`, then waits
    /// for the question to go away.
    @MainActor
    private func answerPanel(deviceName: String, allow: Bool, in app: XCUIApplication) {
        let title = E2EHarness.element(ID.promptTitle, in: app)
        XCTAssertTrue(title.waitForExistence(timeout: 20), "pairing panel did not ask")
        let asked = E2EHarness.displayedText(of: title)
        XCTAssertTrue(
            asked.contains(deviceName),
            "pairing panel asked '\(asked)', not about '\(deviceName)'"
        )
        let identifier = allow ? ID.promptAllow : ID.promptDeny
        let button = app.buttons[identifier].firstMatch
        XCTAssertTrue(
            button.waitForExistence(timeout: 5),
            "pairing panel has no '\(identifier)' button"
        )
        waitForEnabled(button, timeout: 10)
        E2EHarness.activate(button)
        waitForDisappearance(of: title, timeout: 15)
    }

    /// Revokes the device `deviceID` from its row's options menu and
    /// confirms the dialog.
    @MainActor
    private func revokeDevice(id deviceID: Int, in app: XCUIApplication) {
        let options = app.menuButtons[ID.deviceOptions(deviceID)].firstMatch
        XCTAssertTrue(
            options.waitForExistence(timeout: 10),
            "Devices list has no options menu for device \(deviceID). "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(options)
        let revoke = app.menuItems[ID.revoke].firstMatch
        XCTAssertTrue(
            revoke.waitForExistence(timeout: 5),
            "the options menu for device \(deviceID) has no Revoke… item"
        )
        E2EHarness.activate(revoke)
        let confirm = app.sheets.firstMatch.buttons[ID.revokeConfirm]
        XCTAssertTrue(
            confirm.waitForExistence(timeout: 10),
            "revoke confirmation did not appear with its Revoke button. "
                + "Accessibility tree:\n\(app.debugDescription)"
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
        app.launchArguments += E2EHarness.withoutWindowRestoration
        app.launch()
        E2EHarness.assertOnlyMainWindow(in: app)
        return app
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
        let send = app.buttons[E2EHarness.ID.send]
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
}
