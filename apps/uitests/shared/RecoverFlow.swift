import XCTest

/// The recover flow shared by the Mac and iOS tests (task 116): one
/// turn, an unsent draft, kill, the not-reachable line, restart, and
/// within 10 s the line is gone, the composer is enabled, the draft is
/// still there, and sending it round-trips against the restarted maxd.
/// Both platform classes call this from their phase-guarded test; the
/// only platform difference is the iOS foreground note, kept in the
/// iOS class. Compiled into both UI test targets from
/// `apps/uitests/shared` (see `apps/project.yml`).
@MainActor
enum RecoverFlow {

    /// The unsent draft typed before maxd is killed. ASCII only: the
    /// runner's keyboard layout may not produce accented letters.
    private static let draftText = "E2E taslak, henuz gonderilmedi"

    /// Runs the whole recover flow against `app`, already launched.
    static func run(app: XCUIApplication) async throws {
        E2EHarness.sendMessageAndAwaitReply(in: app)
        awaitRunFinished(in: app)
        typeDraft(draftText, in: app)
        let killed = Date()
        try await E2EHarness.postSignal("offline-recover-kill")
        awaitNotReachable(in: app, since: killed)
        let restarted = Date()
        try await E2EHarness.postSignal("offline-recover-restart")
        awaitRecovered(in: app, since: restarted)
        assertDraft(draftText, in: app)
        sendDraftAndAwaitReply(in: app)
    }

    /// The mic control returns only when the run ended, so the chat is
    /// idle when maxd is killed.
    private static func awaitRunFinished(in app: XCUIApplication) {
        XCTAssertTrue(
            app.buttons[E2EHarness.Label.record].waitForExistence(timeout: 15),
            "run did not finish before going offline"
        )
    }

    /// Types `text` into the composer without sending it.
    private static func typeDraft(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(text)
    }

    /// The watch's lost transition must put the not-reachable line under
    /// the composer and disable it, within 10 s of the kill signal.
    private static func awaitNotReachable(in app: XCUIApplication, since signalled: Date) {
        let notReachable = E2EHarness.notReachableElement(in: app)
        XCTAssertTrue(
            notReachable.waitForExistence(timeout: 10),
            "'\(E2EHarness.Label.notReachable)' did not appear within 10 s of the signal. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertLessThan(
            Date().timeIntervalSince(signalled), 10,
            "not-reachable line appeared later than 10 s after the signal"
        )
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10), "composer missing after the loss")
        XCTAssertFalse(composer.isEnabled, "composer is still editable after maxd died")
    }

    /// The watch's live transition must take the line away and enable the
    /// composer again, within 10 s of the restart signal.
    private static func awaitRecovered(in app: XCUIApplication, since signalled: Date) {
        let notReachable = E2EHarness.notReachableElement(in: app)
        XCTAssertTrue(
            notReachable.waitForNonExistence(timeout: 10),
            "'\(E2EHarness.Label.notReachable)' is still there 10 s after the restart. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertLessThan(
            Date().timeIntervalSince(signalled), 10,
            "not-reachable line stayed longer than 10 s after the restart"
        )
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 10), "composer missing after the return")
        XCTAssertTrue(composer.isEnabled, "composer is still disabled after maxd came back")
    }

    /// The draft the loss must not wipe: it lives in the session, not in
    /// the transcript the return reloads, so it survives both transitions.
    private static func assertDraft(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        XCTAssertEqual(
            composer.value as? String ?? "", text,
            "draft did not survive maxd going away and coming back"
        )
    }

    /// Sends the draft and waits for the run to finish. The reply text is
    /// the fixture's one, already on screen from the first turn, so the
    /// round-trip is proven by the run finishing with the composer empty:
    /// a send that fails because maxd is gone puts the text back in the
    /// composer instead (ChatSession.send).
    private static func sendDraftAndAwaitReply(in app: XCUIApplication) {
        let send = app.buttons[E2EHarness.Label.send]
        XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)
        awaitRunFinished(in: app)
        let composer = E2EHarness.composer(in: app)
        XCTAssertEqual(
            composer.value as? String ?? "", "",
            "draft came back into the composer; the send did not reach maxd"
        )
        let reply = E2EHarness.element(containingLabel: E2EHarness.expectedReplyText, in: app)
        XCTAssertTrue(reply.exists, "scripted reply is gone after the return")
    }
}
