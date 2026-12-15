import XCTest

/// Mac stopped screen and Try again recovery (task 112), the test net
/// for the retry screens (tasks 108 and 110).
///
/// Guarded by `MAX_E2E_STOPPED=1`, which only the stopped phase of
/// `run-ui-tests.sh` sets. That phase starts with no maxd at all: it
/// proves 8770/8771 are free (and never kills a maxd it did not
/// start), hands the test a fresh, empty data directory, and runs
/// this test through `run_signalled_test`. With no token file to
/// read, the launch stops on "Max is not running". The test first presses Try again while maxd is still down
/// (the failure path), then POSTs `stopped-ready` to the script's
/// one-shot signal listener on 127.0.0.1:8772 -- the sandboxed test
/// runner cannot write the signal file into the data directory
/// itself (CI on #133: NSCocoaErrorDomain 513) -- the script starts
/// the e2e maxd on the same directory, and the test presses Try
/// again in the same app instance, so recovery cannot pass on a
/// relaunch that reconnects by itself. In every other phase this
/// test skips.
final class MaxMacStoppedUITests: XCTestCase {

    /// The stopped screen ("Max is not running", `MacNotRunningScreen`).
    private static let stoppedScreen = "engine-not-running"
    /// Its title in Turkish, "Max is not running".
    private static let notRunningTitle = "Max çalışmıyor"

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Down, failure path, then recover: the stopped screen shows,
    /// Try again with maxd still down keeps it and re-enables, and
    /// Try again once the script has started maxd opens the chat
    /// and a scripted turn round-trips.
    @MainActor
    func testStoppedScreenTryAgainRecoversWhenMaxdStarts() async throws {
        let dataDirectory = try requireStoppedPhase()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        assertStoppedScreen(in: app)

        app.typeKey("n", modifierFlags: .command)
        E2EHarness.assertOnlyMainWindow(in: app)
        assertStoppedScreen(in: app)

        // Failure path: maxd is still down, so the retry must land
        // back on the stopped screen. A missing token fails the
        // connect at once; the settle wait lets that attempt finish
        // before asserting, so a button left disabled (the spinner
        // shows exactly while it is disabled) would be caught.
        pressTryAgain(in: app)
        try await Task.sleep(nanoseconds: 2_000_000_000)
        assertStoppedScreen(in: app)
        XCTAssertTrue(
            tryAgainButton(in: app).isEnabled,
            "Try again stayed disabled after a failed attempt"
        )

        // Signal run-ui-tests.sh to start the e2e maxd on this data
        // directory, then wait until it answers like the script's
        // own readiness check does, so the press below retries
        // against a live engine rather than racing its startup. The
        // POST goes to the script's one-shot listener on
        // 127.0.0.1:8772, which writes the signal file the script
        // polls for; the listener answers 2xx only for the expected
        // signal name.
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8772/signal/stopped-ready")!)
        request.httpMethod = "POST"
        let (_, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        XCTAssertTrue((200..<300).contains(status), "signal listener answered \(status)")
        try await waitForEngine(dataDirectory: dataDirectory)

        pressTryAgain(in: app)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "chat did not open after Try again. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            stoppedTitle(in: app).waitForNonExistence(timeout: 5),
            "stopped screen stayed up after recovery"
        )
        try E2EHarness.assertMainWindowOnScreen(in: app)
        try E2EHarness.sendMessageAndAwaitReply(in: app)

        // The same key starts a fresh chat once the engine is ready.
        let reply = E2EHarness.element(containingLabel: E2EHarness.expectedReplyText, in: app)
        app.typeKey("n", modifierFlags: .command)
        XCTAssertTrue(reply.waitForNonExistence(timeout: 5), "Command-N did not start a new chat")
        E2EHarness.assertOnlyMainWindow(in: app)
    }

    // MARK: - Phase, screen and engine helpers

    /// The data directory, or a skip when this phase is not the test's.
    @MainActor
    private func requireStoppedPhase() throws -> String {
        let value = ProcessInfo.processInfo.environment["MAX_E2E_STOPPED"] ?? ""
        try XCTSkipUnless(value == "1", "MAX_E2E_STOPPED is not 1; not this test's phase.")
        return try E2EHarness.requireDataDirectory()
    }

    /// The stopped screen's state view.
    @MainActor
    private func stoppedTitle(in app: XCUIApplication) -> XCUIElement {
        E2EHarness.element(Self.stoppedScreen, in: app)
    }

    /// The stopped screen's Try again, inside its state view.
    @MainActor
    private func tryAgainButton(in app: XCUIApplication) -> XCUIElement {
        stoppedTitle(in: app).buttons[E2EHarness.ID.stateAction].firstMatch
    }

    /// The stopped screen is up: its state view, titled in the Turkish the
    /// test launches in, and an enabled Try again.
    @MainActor
    private func assertStoppedScreen(in app: XCUIApplication) {
        XCTAssertTrue(
            stoppedTitle(in: app).waitForExistence(timeout: 25),
            "'\(Self.stoppedScreen)' did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        // A Mac text carries its string as the value, so both are matched.
        let titled = NSPredicate(
            format: "label CONTAINS %@ OR value CONTAINS %@", Self.notRunningTitle, Self.notRunningTitle
        )
        XCTAssertTrue(
            stoppedTitle(in: app).staticTexts.matching(titled).firstMatch.waitForExistence(timeout: 5),
            "the stopped screen is not titled '\(Self.notRunningTitle)'. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        let button = tryAgainButton(in: app)
        XCTAssertTrue(button.waitForExistence(timeout: 5), "no Try again button")
        XCTAssertTrue(button.isEnabled, "Try again is disabled on the stopped screen")
    }

    /// Presses Try again once it can take the click; the screen may
    /// still be settling when the button first exists.
    @MainActor
    private func pressTryAgain(in app: XCUIApplication) {
        let button = tryAgainButton(in: app)
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true AND isEnabled == true"),
            object: button
        )
        XCTAssertEqual(
            XCTWaiter().wait(for: [hittable], timeout: 10), .completed,
            "Try again never became clickable. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(button)
    }

    /// Waits until the maxd the script started answers an
    /// authenticated request with the token it wrote, the same
    /// proof `e2e-maxd.sh` waits for before calling itself ready.
    @MainActor
    private func waitForEngine(dataDirectory: String) async throws {
        let deadline = Date().addingTimeInterval(60)
        while Date() < deadline {
            if await engineAnswers(dataDirectory: dataDirectory) {
                return
            }
            try await Task.sleep(nanoseconds: 500_000_000)
        }
        XCTFail("maxd did not answer within 60 s of the stopped-ready signal")
    }

    /// One authenticated `GET v1/version` against the local maxd;
    /// false while the token file or the engine is not there yet.
    @MainActor
    private func engineAnswers(dataDirectory: String) async -> Bool {
        let tokenPath = dataDirectory + "/local-device-token"
        guard
            let token = try? String(contentsOfFile: tokenPath, encoding: .utf8)
                .trimmingCharacters(in: .whitespacesAndNewlines),
            !token.isEmpty
        else {
            return false
        }
        var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent("v1/version"))
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        guard let (_, response) = try? await URLSession.shared.data(for: request) else {
            return false
        }
        return (response as? HTTPURLResponse)?.statusCode == 200
    }
}
