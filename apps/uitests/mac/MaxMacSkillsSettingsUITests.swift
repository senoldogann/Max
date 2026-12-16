import XCTest

/// Settings → Skills on the Mac (task 663): the pane is listed once the
/// engine advertises skills, and opening it shows the shared empty state
/// or the saved skills' rows, by accessibility identifier. The dress is
/// what is under test, not the catalog's contents, so either state passes;
/// a pane stuck on its spinner or missing altogether does not.
final class MaxMacSkillsSettingsUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSkillsPaneShowsEmptyStateOrRows() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        try check(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )

        try E2EHarness.openSettings(in: app)
        // The row appears only after the engine answers that it has skills,
        // so it gets longer than a static section would need.
        let section = app.descendants(matching: .any)["settings-section-skills"].firstMatch
        try check(
            section.waitForExistence(timeout: 20),
            "Settings has no Skills section. Accessibility tree:\n\(app.debugDescription)"
        )
        section.click()

        let pane = E2EHarness.element("skills-settings", in: app)
        try check(
            pane.waitForExistence(timeout: 10),
            "the Skills pane did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        let settled = NSPredicate(
            format: "identifier == %@ OR identifier BEGINSWITH %@",
            "skills-empty", "skills-row-"
        )
        let state = app.descendants(matching: .any).matching(settled).firstMatch
        try check(
            state.waitForExistence(timeout: 15),
            "the Skills pane showed neither its empty state nor a skill row. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
    }
}
