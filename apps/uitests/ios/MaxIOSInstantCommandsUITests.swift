import XCTest

/// Task 698: Settings shows the instant-commands switch against a
/// real local maxd, whose version answer reports `message_source`.
/// The assertion is on the identifier only, never the visible words,
/// because the app is localized. The switch is not flipped: saving
/// restarts the engine, which the shared phase does not restart.
final class MaxIOSInstantCommandsUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSettingsShowsTheInstantCommandsToggle() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        try E2EHarness.openSettingsFromDrawer(in: app)

        let toggle = app.descendants(matching: .any)["settings-instant-commands-toggle"]
            .firstMatch
        XCTAssertTrue(
            toggle.waitForExistence(timeout: 10),
            "Settings has no instant-commands toggle. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
    }
}
