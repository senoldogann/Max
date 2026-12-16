import XCTest

/// iOS Notifications settings pane (task 334) against a real local maxd:
/// Settings → Notifications lists the four push switches from the engine,
/// turning Finished runs off saves on the engine, and turning it back on
/// restores the switch so the shared chat phase is left as it started.
///
/// Runs in the shared chat phase: the test puts the switch back.
final class MaxIOSNotificationsUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testNotificationsPaneListsTheFourSwitchesAndSavesOne() async throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        try E2EHarness.openSettingsFromDrawer(in: app)

        let row = app.descendants(matching: .any)["settings-row-notifications"].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "Settings has no Notifications row. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(row)

        for kind in ["approval", "finished", "blocked", "question"] {
            let toggle = app.descendants(matching: .any)["push-switch-\(kind)"].firstMatch
            XCTAssertTrue(
                toggle.waitForExistence(timeout: 10),
                "the pane has no \(kind) push switch. "
                    + "Accessibility tree:\n\(app.debugDescription)"
            )
        }

        let finished = app.descendants(matching: .any)["push-switch-finished"].firstMatch
        XCTAssertTrue(finished.isEnabled, "the Finished runs switch is disabled")
        let before = switchValue(finished)
        E2EHarness.activate(finished)
        XCTAssertEqual(
            awaitSwitch(finished, to: before == "1" ? "0" : "1"), .completed,
            "the Finished runs switch did not save. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )

        // Put the switch back so the rest of the shared chat phase sees it on.
        E2EHarness.activate(finished)
        XCTAssertEqual(
            awaitSwitch(finished, to: before), .completed,
            "the Finished runs switch did not restore. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
    }

    @MainActor
    private func switchValue(_ element: XCUIElement) -> String {
        if let value = element.value as? String { return value }
        if let number = element.value as? NSNumber { return number.stringValue }
        return ""
    }

    @MainActor
    private func awaitSwitch(_ element: XCUIElement, to expected: String) -> XCTWaiter.Result {
        let match = NSPredicate { object, _ in
            guard let element = object as? XCUIElement else { return false }
            let value = element.value as? String
            let number = (element.value as? NSNumber)?.stringValue
            return value == expected || number == expected
        }
        return XCTWaiter.wait(
            for: [XCTNSPredicateExpectation(predicate: match, object: element)], timeout: 15
        )
    }
}
