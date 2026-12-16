import XCTest

/// Settings → Browser asks before it imports the owner's Chrome sign-ins
/// (PR #418 review, item 7): Import only opens the consent dialog, and
/// Cancel closes it with no request sent, so neither a result nor an error
/// appears. Runs in the chat phase against its maxd, which lists
/// `chrome_sign_in_import`. The test never confirms: a confirmed import
/// would read the runner's own Chrome profile.
final class MaxMacBrowserSettingsUITests: XCTestCase {

    /// Identifiers of the controls this test reads (`MacBrowserSettingsPane`).
    private enum ID {
        static let importButton = "browser-import-chrome"
        static let confirm = "browser-import-confirm"
        static let cancel = "browser-import-cancel"
        static let result = "browser-profile-result"
        static let error = "browser-profile-error"
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testImportAsksForConsentAndCancelSendsNothing() throws {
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

        let confirm = app.sheets.firstMatch.buttons[ID.confirm]
        XCTAssertTrue(
            confirm.waitForExistence(timeout: 10),
            "Import did not ask for consent first. Accessibility tree:\n" + app.debugDescription
        )
        let cancel = app.sheets.firstMatch.buttons[ID.cancel]
        XCTAssertTrue(cancel.exists, "the consent dialog has no Cancel button")
        E2EHarness.activate(cancel)

        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: confirm
        )
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 10), .completed, "the dialog stayed open")
        XCTAssertFalse(E2EHarness.element(ID.result, in: app).exists, "an import ran after Cancel")
        XCTAssertFalse(E2EHarness.element(ID.error, in: app).exists, "a request was sent after Cancel")
    }
}
