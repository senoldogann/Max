import XCTest

/// iOS permission flow (task 161) against a real local maxd: Settings →
/// Permissions lists the seven policy rows in catalog order and the three
/// coming-soon rows, Send tightens from Default to Block, the engine's own
/// policy shows send = block at revision 2, and the loosening choices are
/// disabled with the footnote under the list.
///
/// Guarded by `MAX_E2E_PERMISSIONS=1`: the policy is engine state, so the
/// phase needs its own fresh maxd (revision 1). In the shared chat phase
/// this test skips. See `apps/uitests/README.md`.
final class MaxIOSPermissionUITests: XCTestCase {

    /// The drawer's settings button, the `tr` value of "Open settings".
    private static let openSettings = "Ayarları aç"

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testTightenSendToBlock() async throws {
        let app = try await launchPermissions()
        PermissionFlow.assertRows(in: app)
        PermissionFlow.assertComingSoon(in: app)

        PermissionFlow.openMenu("send", choice: "inherit", in: app)
        PermissionFlow.choose("block", in: app)
        PermissionFlow.awaitMenuChoice("send", choice: "block", in: app)
        try await PermissionFlow.assertEngine("block", for: "send", revision: 2)

        PermissionFlow.openMenu("send", choice: "block", in: app)
        PermissionFlow.assertDisabled("allow", in: app)
        PermissionFlow.assertDisabled("ask", in: app)
        PermissionFlow.assertFootnote(in: app)
    }

    // MARK: - Navigation

    /// The app on Settings → Permissions, or a skip when this phase is not
    /// the test's.
    @MainActor
    private func launchPermissions() async throws -> XCUIApplication {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_PERMISSIONS"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_PERMISSIONS is not 1; no permissions-phase maxd was arranged "
                + "(run-ui-tests.sh runs that phase; see apps/uitests/README.md)."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        openSettingsFromDrawer(in: app)
        let row = app.descendants(matching: .any)["settings-row-permissions"].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "Settings has no Permissions row. Accessibility tree:\n\(app.debugDescription)"
        )
        PermissionFlow.activate(row)
        PermissionFlow.awaitScreen(in: app)
        return app
    }

    /// Opens the drawer and its settings button.
    @MainActor
    private func openSettingsFromDrawer(in app: XCUIApplication) {
        let menu = app.buttons[E2EHarness.Label.openMenu].firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 20), "no drawer button")
        PermissionFlow.activate(menu)
        let settings = app.buttons[Self.openSettings].firstMatch
        XCTAssertTrue(
            settings.waitForExistence(timeout: 10),
            "the drawer has no settings button. Accessibility tree:\n\(app.debugDescription)"
        )
        PermissionFlow.activate(settings)
    }
}
