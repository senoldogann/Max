import XCTest

/// Settings → Notifications on the Mac, against a real local maxd with the
/// scripted provider (task 334): the pane lists the four push switches by
/// identifier, and a switch's move is saved on the engine and read back.
/// The blocked switch is moved off and on again, so the fixture keeps every
/// push on.
final class MaxMacPushPreferencesUITests: XCTestCase {

    private enum ID {
        static let section = "settings-section-notifications"
        static func toggle(_ kind: String) -> String { "push-switch-\(kind)" }
        static let locked = "push-preferences-locked"
        static let failure = "push-preferences-failure"
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testNotificationsPaneListsFourSwitchesAndBlockedRoundTrips() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        try E2EHarness.openSettings(in: app)
        let row = app.descendants(matching: .any)[ID.section].firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "Settings sidebar has no Notifications section.\n" + app.debugDescription
        )
        E2EHarness.activate(row)

        for kind in ["approval", "finished", "blocked", "question"] {
            XCTAssertTrue(
                app.descendants(matching: .any)[ID.toggle(kind)].firstMatch
                    .waitForExistence(timeout: 15),
                "Notifications pane has no \(kind) switch.\n" + app.debugDescription
            )
        }

        let blocked = app.descendants(matching: .any)[ID.toggle("blocked")].firstMatch
        XCTAssertEqual(blocked.value as? String, "1", "the blocked switch did not start on")
        E2EHarness.activate(blocked)
        XCTAssertTrue(
            waitForValue("0", of: blocked, timeout: 10),
            "the blocked switch did not turn off on the engine"
        )
        E2EHarness.activate(blocked)
        XCTAssertTrue(
            waitForValue("1", of: blocked, timeout: 10),
            "the blocked switch did not turn back on"
        )
        XCTAssertFalse(
            app.descendants(matching: .any)[ID.failure].firstMatch.exists,
            "the pane showed a failure after a saved move"
        )
    }

    /// Polls until the toggle reports `value` ("1" on, "0" off on macOS).
    @MainActor
    private func waitForValue(
        _ value: String, of element: XCUIElement, timeout: TimeInterval
    ) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if (element.value as? String) == value {
                return true
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        return false
    }
}
