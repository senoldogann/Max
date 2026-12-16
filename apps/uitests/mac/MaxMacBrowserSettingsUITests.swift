import XCTest

/// Task 855: the Import control offers local sign-in guidance, never importing
/// from the runner's Chrome. The separate sign-in window remains owner-started.
final class MaxMacBrowserSettingsUITests: XCTestCase {

    /// Identifiers of the controls this test reads (`MacBrowserSettingsPane`).
    private enum ID {
        static let importButton = "browser-import-chrome"
        static let signIn = "browser-open-sign-in-window"
        static let result = "browser-profile-result"
        static let error = "browser-profile-error"
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testImportShowsManualSignInGuidance() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )
        try E2EHarness.openSettings(in: app)
        let section = app.descendants(matching: .any)["settings-section-browser"].firstMatch
        XCTAssertTrue(section.waitForExistence(timeout: 10), "Settings sidebar has no Browser section")
        E2EHarness.activate(section)

        let importButton = app.buttons[ID.importButton].firstMatch
        XCTAssertTrue(
            importButton.waitForExistence(timeout: 15),
            "Settings → Browser did not show the import button. Accessibility tree:\n"
                + app.debugDescription
        )
        E2EHarness.activate(importButton)

        let guidance = E2EHarness.element(ID.result, in: app)
        XCTAssertTrue(guidance.waitForExistence(timeout: 10), "no sign-in guidance")
        XCTAssertTrue(app.buttons[ID.signIn].firstMatch.exists, "no sign-in window control")
        XCTAssertFalse(E2EHarness.element(ID.error, in: app).exists, "an error appeared instead of sign-in guidance")
    }
}
