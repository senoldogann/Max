import XCTest

/// Mac redesign step 9: the onboarding card and the offline retry dress.
///
/// The onboarding test needs a live test maxd for its engine step; the
/// offline retry test runs in the offline phase (`MAX_E2E_OFFLINE=1`) where
/// the cached chat already exists and maxd is stopped.
final class MaxMacRedesign9UITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The welcome window is one centered card with the avatar and name, the
    /// setup rows and the footer pills; Not now closes it as before.
    @MainActor
    func testOnboardingCardShowsItsStepStates() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = XCUIApplication()
        E2EHarness.pointAtTestMaxd(app, dataDirectory: dataDirectory)
        app.launchArguments += [
            "-AppleLanguages", "(tr)",
            "-AppleLocale", "tr_TR",
            "-ApplePersistenceIgnoreState", "YES",
            "-onboardingDismissed", "NO",
        ]
        app.launch()
        let card = E2EHarness.element("onboarding-card", in: app)
        XCTAssertTrue(
            card.waitForExistence(timeout: 25),
            "the onboarding card did not open. Accessibility tree:\\n\\(app.debugDescription)"
        )
        for identifier in [
            "onboarding-header", "setup-agent-row", "setup-login-item-row",
            "onboarding-done", "onboarding-not-now",
        ] {
            XCTAssertTrue(
                E2EHarness.element(identifier, in: app).waitForExistence(timeout: 15),
                "the onboarding card is missing '\\(identifier)'. Accessibility tree:\\n\\(app.debugDescription)"
            )
        }
        E2EHarness.activate(app.buttons["onboarding-not-now"].firstMatch)
        XCTAssertTrue(
            card.waitForNonExistence(timeout: 10),
            "Not now did not close the onboarding card"
        )
    }

    /// Offline retry: pressing Try again while maxd stays down keeps the
    /// cached chat and the notice; the composer stays available.
    @MainActor
    func testOfflineRetryKeepsCachedChat() throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_OFFLINE"] ?? ""
        try XCTSkipUnless(flag == "1", "MAX_E2E_OFFLINE is not 1; not this test's phase.")
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let notReachable = E2EHarness.notReachableElement(in: app)
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 25),
            "the not-reachable line did not appear. Accessibility tree:\\n\\(app.debugDescription)"
        )
        let retry = app.buttons[E2EHarness.ID.stateAction].firstMatch
        XCTAssertTrue(retry.waitForExistence(timeout: 10), "no offline retry button")
        E2EHarness.activate(retry)
        XCTAssertTrue(
            E2EHarness.notReachableElement(in: app).waitForExistence(timeout: 10),
            "offline retry left the cached chat while maxd was still down"
        )
        XCTAssertTrue(
            E2EHarness.transcriptElement(
                containingLabel: E2EHarness.expectedReplyText, in: app
            ).waitForExistence(timeout: 15),
            "offline retry lost the cached reply"
        )
    }
}
