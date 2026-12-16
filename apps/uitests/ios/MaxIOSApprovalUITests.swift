import XCTest

/// iOS approval flows (task 102) against a real local
/// maxd with `apps/uitests/fixtures/approvals.json`: every turn asks
/// through the real approval gate ("Send reply"), then streams the
/// allowed or denied text. Identical turns keep the tests independent
/// of execution order and of how many turns earlier tests consumed.
///
/// Guarded by phase: these run only with `MAX_E2E_APPROVALS=1` -- allow
/// and deny on a fresh maxd with a long window
/// (`MAX_APPROVAL_TIMEOUT_SECONDS=120`), expire on its own maxd with the
/// short one (`30`), so a late card cannot race the expiry (task 114); in
/// the shared chat phase every test here skips. Offline is Mac-only. See
/// `apps/uitests/README.md`.
final class MaxIOSApprovalUITests: XCTestCase {

    /// The card's buttons.
    private enum Card {
        static let allow = E2EHarness.ID.approvalCardAllow
        static let deny = E2EHarness.ID.approvalCardDeny
        static let allowRun = E2EHarness.ID.approvalCardAllowRun
    }

    /// What the fixture's browser_use_control question names: the control
    /// and the site, the arguments the card title is worded from.
    private static let cardTitleParts = ["Send reply", "mail.example"]

    /// The fixture's allowed text; the denied text is its counterpart.
    private static let allowedText = "İzin verildi, devam ediyorum."
    private static let deniedText = "E2E reddedildi: izin verilmedi, duruyorum."

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Allow: the card shows, İzin ver continues the run, allowed text.
    @MainActor
    func testApprovalAllowContinuesRun() async throws {
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)
        // The fixture's send step is never offered the run grant (task 392).
        XCTAssertFalse(app.buttons[Card.allowRun].exists, "unoffered card shows Allow for this run")
        E2EHarness.activate(app.buttons[Card.allow])
        assertText(Self.allowedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.deniedText, in: app).exists,
            "denied text appeared after Allow"
        )
    }

    /// Deny: the card shows, Reddet ends the run with the denied text.
    @MainActor
    func testApprovalDenyEndsRun() async throws {
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)
        E2EHarness.activate(app.buttons[Card.deny])
        assertText(Self.deniedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.allowedText, in: app).exists,
            "allowed text appeared after Deny"
        )
    }


    /// Full text (task 361), on the approvals-full-text fixture: the chat
    /// card's Allow rests until the sheet was scrolled to its end, Deny
    /// never rests, and the Approvals segment row shares the gate and
    /// the read state. Identifiers and enabled state only, never words.
    @MainActor
    func testFullTextGateOpensAfterScrollingToEnd() async throws {
        _ = try requirePhase("MAX_E2E_FULL_TEXT")
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send(E2EHarness.outgoingText, in: app)
        E2EHarness.assertApprovalCardTitle(naming: ["SOUL.md"], in: app)
        let allow = app.buttons[Card.allow].firstMatch
        XCTAssertTrue(allow.waitForExistence(timeout: 5), "no Allow button")
        XCTAssertFalse(allow.isEnabled, "Allow enabled before the full text was read")
        XCTAssertTrue(app.buttons[Card.deny].firstMatch.isEnabled, "Deny must never be gated")
        // The segment row is gated the same way before anything is read.
        let opener = app.buttons[E2EHarness.ID.openProfile].firstMatch
        E2EHarness.activate(opener)
        let profileItem = app.buttons[E2EHarness.ID.openProfileMenuItem].firstMatch
        if profileItem.waitForExistence(timeout: 3) {
            E2EHarness.activate(profileItem)
        }
        let segment = app.buttons[E2EHarness.ID.profileApprovals].firstMatch
        XCTAssertTrue(segment.waitForExistence(timeout: 10), "no Approvals segment")
        E2EHarness.activate(segment)
        let rowAllow = app.buttons[E2EHarness.ID.approvalRowAllow].firstMatch
        XCTAssertTrue(rowAllow.waitForExistence(timeout: 10), "no segment Allow")
        XCTAssertFalse(rowAllow.isEnabled, "segment Allow enabled before reading")
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.approvalRowDeny].firstMatch.isEnabled,
            "segment Deny must never be gated"
        )
        let open = app.buttons[E2EHarness.ID.approvalFullTextOpen].firstMatch
        XCTAssertTrue(open.waitForExistence(timeout: 5), "no full-text open button")
        E2EHarness.activate(open)
        let sheetAllow = app.buttons[E2EHarness.ID.approvalFullTextAllow].firstMatch
        XCTAssertTrue(sheetAllow.waitForExistence(timeout: 5), "no sheet Allow")
        XCTAssertFalse(sheetAllow.isEnabled, "sheet Allow enabled before scrolling")
        let scroll = app.scrollViews[E2EHarness.ID.approvalFullTextScroll].firstMatch
        for _ in 0..<12 where !sheetAllow.isEnabled {
            scroll.swipeUp()
        }
        XCTAssertTrue(sheetAllow.isEnabled, "sheet Allow never enabled at the end")
        E2EHarness.activate(app.buttons[E2EHarness.ID.approvalFullTextClose].firstMatch)
        XCTAssertTrue(rowAllow.isEnabled, "segment Allow still gated after reading")
        E2EHarness.activate(rowAllow)
        assertText(Self.allowedText, in: app, timeout: 8)
    }

    /// Expire: nobody answers within the phase's 30 s approval timeout;
    /// the card's buttons go away and the run ends as denied. A long
    /// window in this phase fails the test here and within a minute.
    @MainActor
    func testApprovalExpireEndsRunAsDenied() async throws {
        let app = try await launchAskRiskyChat()
        requireExpireWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)
        assertText(Self.deniedText, in: app, timeout: expiryWait())
        XCTAssertFalse(app.buttons[Card.allow].exists, "card still offers Allow after expiry")
        XCTAssertFalse(app.buttons[Card.deny].exists, "card still offers Deny after expiry")
    }

    // MARK: - Phase, API and UI helpers

    /// The approval window the phase gave maxd, in seconds, or nil when
    /// the runner got no value (a by-hand run: the engine default applies).
    /// run-ui-tests.sh exports MAX_APPROVAL_TIMEOUT_SECONDS for maxd and
    /// TEST_RUNNER_MAX_APPROVAL_TIMEOUT_SECONDS for the test runner.
    private func approvalWindow() -> Double? {
        let value = ProcessInfo.processInfo.environment["MAX_APPROVAL_TIMEOUT_SECONDS"] ?? ""
        return Double(value)
    }

    /// Allow and deny must act inside the window; 60 s leaves room for a
    /// slow runner's late card. A shorter one is a phase wiring bug, not a
    /// flake to wait out.
    @MainActor
    private func requireActingWindow() {
        guard let window = approvalWindow() else { return }
        XCTAssertGreaterThanOrEqual(
            window, 60,
            "the allow/deny phase needs a long approval window, not \(window) s; "
                + "run-ui-tests.sh sets 120 s"
        )
    }

    /// The expire phase must keep the short window; a long one would make
    /// the card outlive the test and turn a real expiry regression green.
    @MainActor
    private func requireExpireWindow() {
        guard let window = approvalWindow() else { return }
        XCTAssertLessThanOrEqual(
            window, 30,
            "the expire phase needs the short approval window, not \(window) s; "
                + "run-ui-tests.sh sets 30 s"
        )
    }

    /// How long the denied text may take once the card showed: the whole
    /// approval window, then room for a slow runner to draw the text. A
    /// by-hand run has no window to read and waits as long as the phase.
    /// Never more than the phase's 30 s: a failed XCTAssert does not stop
    /// an async test, so a mis-wired long window must not be waited out.
    private func expiryWait() -> TimeInterval {
        min(approvalWindow() ?? 30, 30) + 25
    }

    /// The data directory, or a skip when this phase is not the test's.
    @MainActor
    private func requirePhase(_ flag: String) throws -> String {
        let value = ProcessInfo.processInfo.environment[flag] ?? ""
        try XCTSkipUnless(value == "1", "\(flag) is not 1; not this test's phase.")
        return try E2EHarness.requireDataDirectory()
    }

    /// The app on a new chat with "Ask before risky actions" turned on
    /// through its switch: a new conversation is full_auto, so the mode
    /// must land before the send.
    @MainActor
    private func launchAskRiskyChat() async throws -> XCUIApplication {
        let dataDirectory = try requirePhase("MAX_E2E_APPROVALS")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        E2EHarness.turnOnAskFirst(in: app)
        return app
    }

    /// Types `text` into the composer and sends it.
    @MainActor
    private func send(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(text)
        let send = app.buttons[E2EHarness.ID.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
    }

    /// The approval card the fixture's approval step raises.
    @MainActor
    private func awaitApprovalCard(in app: XCUIApplication) {
        E2EHarness.assertApprovalCardTitle(naming: Self.cardTitleParts, in: app)
        XCTAssertTrue(app.buttons[Card.allow].waitForExistence(timeout: 5), "no Allow button")
        XCTAssertTrue(app.buttons[Card.deny].waitForExistence(timeout: 5), "no Deny button")
    }

    /// An element whose label contains `text` appears within `timeout`.
    @MainActor
    private func assertText(_ text: String, in app: XCUIApplication, timeout: TimeInterval) {
        let element = E2EHarness.transcriptElement(containingLabel: text, in: app)
        XCTAssertTrue(element.waitForExistence(timeout: timeout), "'\(text)' did not appear")
    }
}
