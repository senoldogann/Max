import XCTest

/// Mac approval and offline flows (task 102) against a real local
/// maxd with `apps/uitests/fixtures/approvals.json`: every turn asks
/// through the real approval gate ("Send reply"), then streams the
/// allowed or denied text. Identical turns keep the tests independent
/// of execution order and of how many turns earlier tests consumed.
///
/// Guarded by phase: approvals run only with `MAX_E2E_APPROVALS=1` --
/// allow and deny on a fresh maxd with a long window
/// (`MAX_APPROVAL_TIMEOUT_SECONDS=120`), expire on its own maxd with the
/// short one (`30`), so a late card cannot race the expiry (task 114).
/// Offline runs as a prime test (`MAX_E2E_OFFLINE_PRIME=1`), then
/// run-ui-tests.sh kills maxd through its pid file and runs the offline
/// test (`MAX_E2E_OFFLINE=1`), because the Mac test runner may not be
/// allowed to signal another process. The live-offline test (task 111)
/// runs in its own phase on the chat fixture, in one xcodebuild
/// invocation: it sends one turn, POSTs `offline-live-ready` to the
/// script's one-shot signal listener on 127.0.0.1:8772, and the script
/// kills maxd through the same pid file; the same test then watches
/// the not-reachable line appear while the chat is open. A second
/// invocation cannot attach: CI on #133 showed the XCUITest session
/// ends the app when the first invocation ends. In the shared chat
/// phase every test here skips. See `apps/uitests/README.md`.
final class MaxMacApprovalUITests: XCTestCase {

    /// The card's buttons, so the chat card is never confused with the
    /// Approvals inspector's row for the same approval.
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

    /// Typed into the composer while offline, never sent. ASCII only:
    /// the runner's keyboard layout may not produce accented letters.
    private static let offlineDraftText = "E2E cevrimdisi taslak"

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
        decide(Card.allow, in: app)
        assertText(Self.allowedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.deniedText, in: app).exists,
            "denied text appeared after Allow. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// The first approval gives the test a deterministic slow run without a sleep.
    @MainActor
    func testSendWhileReplyWaitsAndShowsBothRepliesInOrder() async throws {
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send("First message", in: app)
        awaitApprovalCard(in: app)
        send("Second message", in: app)
        let queued = app.descendants(matching: .any)["chat-message-queued"].firstMatch
        XCTAssertTrue(queued.waitForExistence(timeout: 8))
        XCTAssertTrue(E2EHarness.transcriptElement(containingLabel: "Second message", in: app).exists)
        decide(Card.allow, in: app)
        assertText(Self.allowedText, in: app, timeout: 8)
        awaitApprovalCard(in: app)
        XCTAssertTrue(queued.waitForNonExistence(timeout: 8))
        decide(Card.deny, in: app)
        assertText(Self.deniedText, in: app, timeout: 8)
        let first = E2EHarness.transcriptElement(containingLabel: Self.allowedText, in: app)
        let second = E2EHarness.transcriptElement(containingLabel: Self.deniedText, in: app)
        XCTAssertLessThan(first.frame.midY, second.frame.midY)
    }

    /// Deny: the card shows, Reddet ends the run with the denied text.
    @MainActor
    func testApprovalDenyEndsRun() async throws {
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)
        decide(Card.deny, in: app)
        assertText(Self.deniedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.allowedText, in: app).exists,
            "allowed text appeared after Deny. Accessibility tree:\n\(app.debugDescription)"
        )
    }


    /// Task 854: while an approval waits, the rail avatar's badge
    /// counts it off the chat and its menu offers Approvals, opening
    /// the inspector on the Approvals segment.
    @MainActor
    func testAvatarMenuApprovalsOpensInspectorSegment() async throws {
        let app = try await launchAskRiskyChat()
        requireActingWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)

        // Setup's ask-first switch leaves the inspector open on
        // Approvals; close it first, or the assertions below pass even
        // if the menu item does nothing.
        let segment = app.buttons["inspector-segment-approvals"].firstMatch
        if segment.exists {
            let close = app.buttons["inspector-close"].firstMatch
            XCTAssertTrue(close.waitForExistence(timeout: 10), "no inspector close x")
            E2EHarness.activate(close)
        }
        XCTAssertTrue(
            segment.waitForNonExistence(timeout: 10),
            "the Approvals segment is still there before the menu item"
        )

        let feed = app.buttons[E2EHarness.ID.rail("feed")].firstMatch
        XCTAssertTrue(feed.waitForExistence(timeout: 10), "no Feed rail icon")
        E2EHarness.activate(feed)
        let avatar = E2EHarness.element(E2EHarness.ID.railAvatar, in: app)
        XCTAssertTrue(avatar.waitForExistence(timeout: 10), "no rail avatar off the chat")
        E2EHarness.activate(avatar)
        let approvals = app.menuItems["avatar-menu-approvals"].firstMatch
        XCTAssertTrue(
            approvals.waitForExistence(timeout: 10),
            "the avatar menu has no Approvals item while one waits. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(segment.exists, "the Approvals segment appeared before the menu item")
        E2EHarness.activate(approvals)
        XCTAssertTrue(segment.waitForExistence(timeout: 10), "no Approvals segment")
        XCTAssertTrue(segment.isSelected, "the inspector did not open on Approvals")
        // Decide from the segment so no approval leaks into later tests.
        decide(E2EHarness.ID.approvalRowAllow, in: app)
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.approvalRowAllow].firstMatch
                .waitForNonExistence(timeout: 10),
            "the decided approval still waits in the segment"
        )
    }

    /// Full text (task 361), on the approvals-full-text fixture: the chat
    /// card's Allow rests until the sheet was scrolled to its end, Deny
    /// never rests, and closing the sheet leaves the card's Allow open.
    /// The inspector row shares the same block and gate. Identifiers and
    /// enabled state only, never words.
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
        let open = app.buttons[E2EHarness.ID.approvalFullTextOpen].firstMatch
        XCTAssertTrue(open.waitForExistence(timeout: 5), "no full-text open button")
        E2EHarness.activate(open)
        let sheetAllow = app.buttons[E2EHarness.ID.approvalFullTextAllow].firstMatch
        XCTAssertTrue(sheetAllow.waitForExistence(timeout: 5), "no sheet Allow")
        XCTAssertFalse(sheetAllow.isEnabled, "sheet Allow enabled before scrolling")
        let scroll = app.scrollViews[E2EHarness.ID.approvalFullTextScroll].firstMatch
        E2EHarness.activate(scroll)
        for _ in 0..<20 where !sheetAllow.isEnabled {
            scroll.scroll(byDeltaX: 0, deltaY: -600)
        }
        XCTAssertTrue(sheetAllow.isEnabled, "sheet Allow never enabled at the end")
        E2EHarness.activate(app.buttons[E2EHarness.ID.approvalFullTextClose].firstMatch)
        XCTAssertTrue(allow.isEnabled, "card Allow still gated after reading")
        decide(Card.allow, in: app)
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
        // The card may still be leaving when the denied text lands.
        for button in [Card.allow, Card.deny] {
            XCTAssertTrue(
                app.buttons[button].waitForNonExistence(timeout: 5),
                "card still offers '\(button)' after expiry. Accessibility tree:\n\(app.debugDescription)"
            )
        }
    }

    /// Offline prime: one chat turn against the live maxd, so the app
    /// caches the history the offline test then relaunches onto.
    /// run-ui-tests.sh kills maxd between this test and that one.
    @MainActor
    func testOfflineHistoryPrime() throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE_PRIME")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        // The mic control returns only when the run ended and the cache
        // was written, so the relaunch has history to show.
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.record].waitForExistence(timeout: 15),
            "run did not finish before going offline"
        )
        app.terminate()
    }

    /// Offline: maxd is already dead (run-ui-tests.sh killed it through
    /// its pid file after the prime test), so the relaunch shows the
    /// cached history under the not-reachable line. The chat exists, so
    /// the composer stays writable (#402): a message written now waits
    /// in the journal and goes out when maxd is back. This test only
    /// types, it does not send: a sent message would stay journaled for
    /// a conversation the next phase's fresh maxd does not have, and
    /// its recovery would land in that phase's composer. The recover
    /// flow sends offline and watches the message go out on restart.
    @MainActor
    func testOfflineHistoryStaysWritable() throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let notReachable = E2EHarness.notReachableElement(in: app)
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 25),
            "the not-reachable line did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        try E2EHarness.assertSaysNotReachable(notReachable)
        assertText(E2EHarness.expectedReplyText, in: app, timeout: 10)
        assertComposerWritableOffline(in: app)
    }

    /// Live-offline (task 111): one chat turn against the live maxd,
    /// then signal run-ui-tests.sh to kill maxd and watch the
    /// not-reachable line appear while the chat is still open, in the
    /// same test and the same app instance. One invocation: the
    /// XCUITest session ends the app when the xcodebuild call ends
    /// (CI on #133: the attach test found no running app), so no
    /// second invocation can join the primed app. The script kills
    /// maxd through its pid file -- the test runner may not be allowed
    /// to signal another process -- and fails the phase if this test
    /// exits before signalling. The signal is an HTTP POST to the
    /// script's one-shot listener: the runner is sandboxed and cannot
    /// write the signal file into the data directory itself (CI on
    /// #133: NSCocoaErrorDomain 513).
    @MainActor
    func testOfflineLiveNoticesKilledMaxd() async throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE_LIVE")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        // The mic control returns only when the run ended, so the chat
        // is idle when maxd is killed.
        XCTAssertTrue(
            app.buttons[E2EHarness.ID.record].waitForExistence(timeout: 15),
            "run did not finish before going offline"
        )
        // Signal run-ui-tests.sh to kill maxd, then the watch's lost
        // transition must put the not-reachable line under the composer
        // and leave it writable, within 10 s of the signal. The POST goes to
        // the script's one-shot listener on 127.0.0.1:8772, which
        // writes the signal file the script polls for; the listener
        // answers 2xx only for the expected signal name.
        let signalled = Date()
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8772/signal/offline-live-ready")!)
        request.httpMethod = "POST"
        let (_, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        XCTAssertTrue((200..<300).contains(status), "signal listener answered \(status)")
        let notReachable = E2EHarness.notReachableElement(in: app)
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 10),
            "the not-reachable line did not appear within 10 s of the signal. Accessibility tree:\n\(app.debugDescription)"
        )
        try E2EHarness.assertSaysNotReachable(notReachable)
        XCTAssertLessThan(
            Date().timeIntervalSince(signalled), 10,
            "not-reachable line appeared later than 10 s after the signal"
        )
        // The loss must not wipe the transcript the chat was showing.
        assertText(E2EHarness.expectedReplyText, in: app, timeout: 10)
        // The chat exists, so the composer stays writable (#402); like
        // the offline-history test this only types, so no journal entry
        // leaks into the next phase. The recover flow sends offline.
        assertComposerWritableOffline(in: app)
    }

    /// The composer takes text while maxd is unreachable in a chat that
    /// exists (#402, `docs/architecture/apps/offline-composer.md` "Writing while Max is
    /// unreachable"): enabled, and typed text lands in it.
    @MainActor
    private func assertComposerWritableOffline(in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10), "composer missing offline")
        XCTAssertTrue(composer.isEnabled, "composer is not editable offline in an existing chat")
        E2EHarness.activate(composer)
        composer.typeText(Self.offlineDraftText)
        XCTAssertTrue(
            E2EHarness.composerText(in: app).contains(Self.offlineDraftText),
            "typed text did not land in the offline composer: "
                + "'\(E2EHarness.composerText(in: app))'"
        )
    }

    // MARK: - Phase, API and UI helpers

    /// Skips unless this is the test's phase.
    @MainActor
    private func requireFlag(_ flag: String) throws {
        let value = ProcessInfo.processInfo.environment[flag] ?? ""
        try XCTSkipUnless(value == "1", "\(flag) is not 1; not this test's phase.")
    }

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
        try requireFlag(flag)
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

    /// The approval card the fixture's approval step raises, titled with
    /// the fixture's control and site.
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
        XCTAssertTrue(
            element.waitForExistence(timeout: timeout),
            "'\(text)' did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Clicks the card's `identifier` button once it can take the click;
    /// the card may still be animating in when its buttons first exist.
    /// The Approvals inspector, left open by the ask-first switch, lists
    /// the same approval with its own buttons under other identifiers.
    @MainActor
    private func decide(_ identifier: String, in app: XCUIApplication) {
        let button = app.buttons[identifier].firstMatch
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true AND isEnabled == true"),
            object: button
        )
        XCTAssertEqual(
            XCTWaiter().wait(for: [hittable], timeout: 5), .completed,
            "'\(identifier)' never became clickable. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(button)
    }
}
