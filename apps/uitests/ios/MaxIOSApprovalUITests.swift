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
/// short one (`12`), so a late card cannot race the expiry (task 114); in
/// the shared chat phase every test here skips. Offline is Mac-only. See
/// `apps/uitests/README.md`.
final class MaxIOSApprovalUITests: XCTestCase {

    /// Turkish labels, each the `tr` value of a shipped MaxKit string.
    private enum Label {
        /// Approval card title, "Allow Max to continue?".
        static let cardTitle = "Max devam etsin mi?"
        /// Approval card allow button, "Allow".
        static let allow = "İzin ver"
        /// Approval card deny button, "Deny".
        static let deny = "Reddet"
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
        E2EHarness.activate(app.buttons[Label.allow])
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
        E2EHarness.activate(app.buttons[Label.deny])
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
        XCTAssertFalse(app.buttons[Label.allow].exists, "card still offers Allow after expiry")
        XCTAssertFalse(app.buttons[Label.deny].exists, "card still offers Deny after expiry")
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
                + "run-ui-tests.sh sets 12 s"
        )
    }

    /// The data directory, or a skip when this phase is not the test's.
    @MainActor
    private func requirePhase(_ flag: String) throws -> String {
        let value = ProcessInfo.processInfo.environment[flag] ?? ""
        try XCTSkipUnless(value == "1", "\(flag) is not 1; not this test's phase.")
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
        XCTAssertTrue(element.waitForExistence(timeout: timeout), "'\(text)' did not appear")
    }
}
