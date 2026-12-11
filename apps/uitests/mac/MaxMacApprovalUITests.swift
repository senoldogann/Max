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
/// short one (`12`), so a late card cannot race the expiry (task 114).
/// Offline runs as a prime test (`MAX_E2E_OFFLINE_PRIME=1`), then
/// run-ui-tests.sh kills maxd through its pid file and runs the read-only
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

    /// Turkish labels, each the `tr` value of a shipped MaxKit string.
    private enum Label {
        /// Approval card title, "Allow Max to continue?".
        static let cardTitle = "Max devam etsin mi?"
        /// Approval card allow button, "Allow".
        static let allow = "İzin ver"
        /// Approval card deny button, "Deny".
        static let deny = "Reddet"
        /// Composer mic button when idle, "Record a voice message".
        static let record = "Sesli mesaj kaydet"
        /// Read-only history line prefix, "Max is not reachable. …".
        static let notReachable = "Max'e ulaşılamıyor"
    }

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
        decide(Label.allow, in: app)
        assertText(Self.allowedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.deniedText, in: app).exists,
            "denied text appeared after Allow"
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
        decide(Label.allow, in: app)
        assertText(Self.allowedText, in: app, timeout: 8)
        awaitApprovalCard(in: app)
        XCTAssertTrue(queued.waitForNonExistence(timeout: 8))
        decide(Label.deny, in: app)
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
        decide(Label.deny, in: app)
        assertText(Self.deniedText, in: app, timeout: 8)
        XCTAssertFalse(
            E2EHarness.transcriptElement(containingLabel: Self.allowedText, in: app).exists,
            "allowed text appeared after Deny"
        )
    }

    /// Expire: nobody answers within the phase's 12 s approval timeout;
    /// the card's buttons go away and the run ends as denied. A long
    /// window in this phase fails the test here, not 25 s later.
    @MainActor
    func testApprovalExpireEndsRunAsDenied() async throws {
        let app = try await launchAskRiskyChat()
        requireExpireWindow()
        send(E2EHarness.outgoingText, in: app)
        awaitApprovalCard(in: app)
        assertText(Self.deniedText, in: app, timeout: 25)
        // The card may still be leaving when the denied text lands.
        for label in [Label.allow, Label.deny] {
            XCTAssertTrue(
                app.buttons[label].waitForNonExistence(timeout: 5),
                "card still offers '\(label)' after expiry. Accessibility tree:\n\(app.debugDescription)"
            )
        }
    }

    /// Offline prime: one chat turn against the live maxd, so the app
    /// caches the history the read-only test then relaunches onto.
    /// run-ui-tests.sh kills maxd between this test and that one.
    @MainActor
    func testOfflineHistoryPrime() throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE_PRIME")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        E2EHarness.sendMessageAndAwaitReply(in: app)
        // The mic control returns only when the run ended and the cache
        // was written, so the relaunch has history to show.
        XCTAssertTrue(
            app.buttons[Label.record].waitForExistence(timeout: 15),
            "run did not finish before going offline"
        )
        app.terminate()
    }

    /// Offline: maxd is already dead (run-ui-tests.sh killed it through
    /// its pid file after the prime test), so the relaunch shows the
    /// cached history read-only under the not-reachable line.
    @MainActor
    func testOfflineHistoryIsReadOnly() throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        // The not-reachable caption carries its text as the value only. No
        // sidebar row in this phase can contain it, so the value match is safe.
        let notReachable = app.staticTexts
            .matching(NSPredicate(format: "value CONTAINS %@", Label.notReachable)).firstMatch
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 25),
            "'\(Label.notReachable)' did not appear. Accessibility tree:\n\(app.debugDescription)"
        )
        assertText(E2EHarness.expectedReplyText, in: app, timeout: 10)
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10), "composer missing offline")
        XCTAssertFalse(composer.isEnabled, "composer is editable on cached history")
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
        E2EHarness.sendMessageAndAwaitReply(in: app)
        // The mic control returns only when the run ended, so the chat
        // is idle when maxd is killed.
        XCTAssertTrue(
            app.buttons[Label.record].waitForExistence(timeout: 15),
            "run did not finish before going offline"
        )
        // Signal run-ui-tests.sh to kill maxd, then the watch's lost
        // transition must put the not-reachable line under the composer
        // and disable it, within 10 s of the signal. The POST goes to
        // the script's one-shot listener on 127.0.0.1:8772, which
        // writes the signal file the script polls for; the listener
        // answers 2xx only for the expected signal name.
        let signalled = Date()
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8772/signal/offline-live-ready")!)
        request.httpMethod = "POST"
        let (_, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        XCTAssertTrue((200..<300).contains(status), "signal listener answered \(status)")
        // The caption carries its text as the value only (see the
        // read-only test); no sidebar row in this phase can hold it,
        // so the value match is safe.
        let notReachable = app.staticTexts
            .matching(NSPredicate(format: "value CONTAINS %@", Label.notReachable)).firstMatch
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 10),
            "'\(Label.notReachable)' did not appear within 10 s of the signal. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertLessThan(
            Date().timeIntervalSince(signalled), 10,
            "not-reachable line appeared later than 10 s after the signal"
        )
        // The loss must not wipe the transcript the chat was showing.
        assertText(E2EHarness.expectedReplyText, in: app, timeout: 10)
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10), "composer missing after the loss")
        XCTAssertFalse(composer.isEnabled, "composer is still editable after maxd died")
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
                + "run-ui-tests.sh sets 12 s"
        )
    }

    /// The data directory, or a skip when this phase is not the test's.
    @MainActor
    private func requirePhase(_ flag: String) throws -> String {
        try requireFlag(flag)
        return try E2EHarness.requireDataDirectory()
    }

    /// A fresh ask_risky conversation through the API, then the app on it:
    /// a new conversation is full_auto, so the PATCH must land before the
    /// send, and the app opens the newest chat, which is this one.
    @MainActor
    private func launchAskRiskyChat() async throws -> XCUIApplication {
        let dataDirectory = try requirePhase("MAX_E2E_APPROVALS")
        let token = try String(
            contentsOfFile: dataDirectory + "/local-device-token", encoding: .utf8
        ).trimmingCharacters(in: .whitespacesAndNewlines)
        let created: CreatedConversation = try await api(
            method: "POST", path: "v1/conversations", token: token,
            body: CreateConversationBody()
        )
        let _: CreatedConversation = try await api(
            method: "PATCH", path: "v1/conversations/\(created.id)", token: token,
            body: ApprovalModeBody(approvalMode: "ask_risky")
        )
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        return app
    }

    /// The conversation the API answers with; only the id is read.
    private struct CreatedConversation: Decodable {
        let id: String
    }

    /// The empty body a conversation creation takes.
    private struct CreateConversationBody: Encodable {}

    /// The approval-mode patch body.
    private struct ApprovalModeBody: Encodable {
        let approvalMode: String

        enum CodingKeys: String, CodingKey {
            case approvalMode = "approval_mode"
        }
    }

    /// One authenticated JSON call to the local maxd.
    @MainActor
    private func api<Body: Encodable, Response: Decodable>(
        method: String, path: String, token: String, body: Body
    ) async throws -> Response {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8770/\(path)")!)
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        XCTAssertTrue((200..<300).contains(status), "\(method) \(path) answered \(status)")
        return try JSONDecoder().decode(Response.self, from: data)
    }

    /// Types `text` into the composer and sends it.
    @MainActor
    private func send(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(text)
        let send = app.buttons[E2EHarness.Label.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
    }

    /// The approval card the fixture's approval step raises.
    @MainActor
    private func awaitApprovalCard(in app: XCUIApplication) {
        assertText(Label.cardTitle, in: app, timeout: 15)
        XCTAssertTrue(app.buttons[Label.allow].waitForExistence(timeout: 5), "no Allow button")
        XCTAssertTrue(app.buttons[Label.deny].waitForExistence(timeout: 5), "no Deny button")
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

    /// Clicks the card's `label` button once it can take the click; the
    /// card may still be animating in when its buttons first exist.
    @MainActor
    private func decide(_ label: String, in app: XCUIApplication) {
        let button = app.buttons[label]
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true AND isEnabled == true"),
            object: button
        )
        XCTAssertEqual(
            XCTWaiter().wait(for: [hittable], timeout: 5), .completed,
            "'\(label)' never became clickable. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(button)
    }
}
