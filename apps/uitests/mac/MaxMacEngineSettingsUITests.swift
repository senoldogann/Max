import Foundation
import XCTest

/// The Mac's iPhone access states, driven through the real settings card
/// against a local maxd (task 590): the pairing sheet's setup text, then the
/// Settings → Engine fields and their draft states.
///
/// No save runs: the engine stops after `PUT /v1/settings`, and the pairing
/// phase's maxd is not restarted by the script, so a save would break every
/// test that follows. The test proves the states before a save instead — both
/// fields read from the engine, Save off while the port is reserved with the
/// reason shown, on once the draft is valid, off again after Revert, whose
/// draft is the engine's own values. Guarded by `MAX_E2E_PAIRING=1`, whose
/// phase starts a maxd with no `MAX_PUBLIC_URL`, so the address field starts
/// empty. The draft is never compared with the provider: the scripted test
/// engine reports `scripted`, which the pane shows as the Claude subscription,
/// so a change is already pending when the pane opens.
final class MaxMacEngineSettingsUITests: XCTestCase {

    /// Identifiers of the controls this test reads (`MacPairingSheet`,
    /// `MacDevicesView`, `MacEngineSettingsPane`, `MacSettingsView`).
    private enum ID {
        static let pairIPhone = "devices-pair-iphone"
        static let needsTailscale = "pairing-needs-tailscale"
        static let sheetDone = "pairing-sheet-done"
        static let publicURL = "engine-public-url"
        static let tailnetPort = "engine-tailnet-port"
        static let draftProblem = "engine-draft-problem"
        static let instantCommands = "settings-instant-commands-toggle"
        static let save = "engine-save"
        static let revert = "engine-revert"
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Devices → Pair an iPhone shows the Tailscale setup text, then
    /// Settings → Engine moves through its draft states and back.
    @MainActor
    func testEngineSettingsDraftStates() throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_PAIRING"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_PAIRING is not 1; the pairing phase did not start a maxd for this class."
        )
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
        E2EHarness.activate(app.buttons[ID.sheetDone])

        selectSettingsSection("engine", in: app)
        XCTAssertTrue(
            E2EHarness.element(ID.instantCommands, in: app).waitForExistence(timeout: 15),
            "Settings → Engine has no instant-commands toggle"
        )
        let address = E2EHarness.element(ID.publicURL, in: app)
        let port = E2EHarness.element(ID.tailnetPort, in: app)
        XCTAssertTrue(
            address.waitForExistence(timeout: 15),
            "Settings → Engine did not show the address field. Accessibility tree:\n"
                + app.debugDescription
        )
        XCTAssertTrue(port.waitForExistence(timeout: 5), "no tailnet port field")

        replaceText(in: port, with: "443", in: app)
        XCTAssertTrue(
            E2EHarness.element(ID.draftProblem, in: app).waitForExistence(timeout: 5),
            "a reserved port was accepted without the reason"
        )
        XCTAssertFalse(
            E2EHarness.element(ID.save, in: app).isEnabled, "Save was on for a reserved port"
        )

        replaceText(in: port, with: "8772", in: app)
        replaceText(in: address, with: "https://e2e-mac.tailnet-test.ts.net", in: app)
        waitForDisappearance(of: E2EHarness.element(ID.draftProblem, in: app), timeout: 5)
        XCTAssertTrue(
            waitForEnabled(E2EHarness.element(ID.save, in: app), timeout: 10),
            "Save stayed off for a valid address and port"
        )

        E2EHarness.activate(app.buttons[ID.revert])
        XCTAssertFalse(
            E2EHarness.element(ID.save, in: app).isEnabled,
            "Save stayed on after Revert"
        )
    }

    /// Settings → Claude shows the model and effort pickers the route feeds
    /// (task 629). The pairing phase runs the current maxd, which lists
    /// `provider_models`; the controls are found by identifier only.
    @MainActor
    func testClaudeSettingsShowsModelAndEffortPickers() throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_PAIRING"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_PAIRING is not 1; the pairing phase did not start a maxd for this class."
        )
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 20))
        try openSettings(in: app)
        selectSettingsSection("claude", in: app)
        XCTAssertTrue(
            E2EHarness.element("settings-claude-model", in: app)
                .waitForExistence(timeout: 15),
            "Settings → Claude did not show the model picker"
        )
        XCTAssertTrue(
            E2EHarness.element("settings-claude-effort", in: app)
                .waitForExistence(timeout: 5),
            "Settings → Claude did not show the effort picker"
        )
    }

    // MARK: - Navigation

    /// Opens the settings card from the icon at the foot of the rail.
    @MainActor
    private func openSettings(in app: XCUIApplication) throws {
        try E2EHarness.openSettings(in: app)
        selectSettingsSection("devices", in: app)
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

    /// Opens the pairing sheet from Settings → Devices.
    @MainActor
    private func openPairingSheet(in app: XCUIApplication) {
        let pairButton = app.buttons[ID.pairIPhone]
        XCTAssertTrue(
            pairButton.waitForExistence(timeout: 15),
            "Settings → Devices did not show 'Pair an iPhone…'"
        )
        E2EHarness.activate(pairButton)
    }

    // MARK: - Typing

    /// Replaces the field's text: the field takes focus, Select all takes the
    /// old value, and the new one is typed over it.
    @MainActor
    private func replaceText(in field: XCUIElement, with text: String, in app: XCUIApplication) {
        XCTAssertTrue(field.waitForExistence(timeout: 10), "the field to type into is missing")
        E2EHarness.activate(field)
        app.typeKey("a", modifierFlags: .command)
        field.typeText(text)
    }

    /// Polls until `element` is enabled, so a state that settles late is not
    /// read too early.
    @MainActor
    private func waitForEnabled(_ element: XCUIElement, timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if element.isEnabled {
                return true
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        return false
    }

    /// Polls until `element` is gone.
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
