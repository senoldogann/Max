import XCTest

/// iOS permission flow (task 161) against a real local maxd: Settings →
/// Permissions lists the eight policy rows in catalog order, Send tightens
/// from Default to Block, the engine’s own policy shows send = block at
/// revision 2, and the loosening choices are disabled with the footnote
/// under the list.
///
/// Guarded by `MAX_E2E_PERMISSIONS=1`: the policy is engine state, so the
/// phase needs its own fresh maxd (revision 1). In the shared chat phase
/// this test skips. See `apps/uitests/README.md`.
final class MaxIOSPermissionUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testTightenSendToBlock() async throws {
        let app = try await launchPermissions()
        try PermissionFlow.assertRows(in: app)
        try PermissionFlow.assertNoSiteRules(in: app)
        try PermissionFlow.assertEscStopRow(in: app)

        try PermissionFlow.openMenu("send", choice: "inherit", in: app)
        try PermissionFlow.choose("block", in: app)
        try PermissionFlow.awaitMenuChoice("send", choice: "block", in: app)
        try await PermissionFlow.assertEngine("block", for: "send", revision: 2)

        try PermissionFlow.openMenu("send", choice: "block", in: app)
        try PermissionFlow.assertDisabled("allow", in: app)
        try PermissionFlow.assertDisabled("ask", in: app)
        try PermissionFlow.assertFootnote(in: app)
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
        try check(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        try PermissionFlow.assertNoNeverAskPill(in: app)
        try E2EHarness.openSettingsFromDrawer(in: app)
        let row = app.descendants(matching: .any)["settings-row-permissions"].firstMatch
        try check(
            row.waitForExistence(timeout: 10),
            "Settings has no Permissions row. Accessibility tree:\n\(app.debugDescription)"
        )
        PermissionFlow.activate(row)
        try PermissionFlow.awaitScreen(in: app)
        try PermissionFlow.assertNeverAskSwitchOff(in: app)
        return app
    }
}
