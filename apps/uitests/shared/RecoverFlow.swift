import XCTest

/// The recover flow shared by the Mac and iOS tests (task 116): one
/// turn, an unsent draft, kill, the not-reachable line with the
/// composer still writable, the draft sent offline and waiting to go
/// out, restart, and within 10 s of maxd answering again the line is
/// gone and the queued message has gone out against the restarted maxd.
/// Both platform classes call this from their phase-guarded test; the
/// only platform difference is the iOS foreground note, kept in the
/// iOS class. Compiled into both UI test targets from
/// `apps/uitests/shared` (see `apps/project.yml`). Checks throw through
/// `check(_:_:)`, so the flow ends at its first failure (task 476).
@MainActor
enum RecoverFlow {

    /// The draft typed before maxd is killed and sent while it is down. ASCII only: the
    /// runner's keyboard layout may not produce accented letters.
    private static let draftText = "E2E taslak, henuz gonderilmedi"

    /// Runs the whole recover flow against `app`, already launched.
    static func run(app: XCUIApplication) async throws {
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        try awaitRunFinished(in: app)
        typeDraft(draftText, in: app)
        let killed = Date()
        try await E2EHarness.postSignal("offline-recover-kill")
        try awaitNotReachable(in: app, since: killed)
        try assertDraft(draftText, in: app)
        try sendDraftOffline(in: app)
        try await E2EHarness.postSignal("offline-recover-restart")
        try await E2EHarness.awaitMaxdUp(timeout: 60)
        try awaitRecovered(in: app, since: Date())
        #if os(macOS)
            try E2EHarness.assertMainWindowOnScreen(in: app)
        #endif
        try awaitQueuedMessageSent(in: app)
    }

    /// The mic control returns only when the run ended, so the chat is
    /// idle when maxd is killed.
    private static func awaitRunFinished(in app: XCUIApplication) throws {
        try check(
            app.buttons[E2EHarness.ID.record].waitForExistence(timeout: 15),
            "run did not finish"
        )
    }

    /// Types `text` into the composer without sending it.
    private static func typeDraft(_ text: String, in app: XCUIApplication) {
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(text)
    }

    /// The watch's lost transition must put the not-reachable line under
    /// the composer and leave it writable -- the chat exists, so a
    /// message written now waits in the journal (#402) -- within 10 s
    /// of the kill signal.
    private static func awaitNotReachable(in app: XCUIApplication, since signalled: Date) throws {
        let notReachable = E2EHarness.notReachableElement(in: app)
        try check(
            notReachable.waitForExistence(timeout: 10),
            "the not-reachable line did not appear within 10 s of the signal. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        let appeared = Date().timeIntervalSince(signalled)
        try check(
            appeared < 10,
            "not-reachable line appeared \(appeared) s after the signal, later than 10 s"
        )
        try E2EHarness.assertSaysNotReachable(notReachable)
        let composer = E2EHarness.composer(in: app)
        try check(composer.waitForExistence(timeout: 10), "composer missing after the loss")
        try check(
            composer.isEnabled, "composer is not editable offline in an existing chat"
        )
    }

    /// Sends the draft while maxd is down: it leaves the composer, its
    /// bubble shows in the transcript, and the "Waiting to send" caption
    /// under it says maxd has not seen it yet (#402).
    private static func sendDraftOffline(in app: XCUIApplication) throws {
        let send = app.buttons[E2EHarness.ID.send]
        try check(send.waitForExistence(timeout: 5), "send button missing offline")
        E2EHarness.activate(send)
        let waiting = E2EHarness.element(E2EHarness.ID.waitingToSend, in: app)
        try check(
            waiting.waitForExistence(timeout: 10),
            "offline message does not show as waiting to send. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        try check(
            E2EHarness.transcriptElement(containingLabel: draftText, in: app).exists,
            "offline message bubble is missing"
        )
        try checkEqual(
            E2EHarness.composerText(in: app), "",
            "draft stayed in the composer; the offline send did not queue it"
        )
    }

    /// The watch's live transition must take the line away and enable the
    /// composer again, within 10 s of the restarted maxd answering.
    private static func awaitRecovered(in app: XCUIApplication, since signalled: Date) throws {
        let notReachable = E2EHarness.notReachableElement(in: app)
        try check(
            notReachable.waitForNonExistence(timeout: 10),
            "the not-reachable line is still there 10 s after the restart. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        let stayed = Date().timeIntervalSince(signalled)
        try check(
            stayed < 10,
            "not-reachable line stayed \(stayed) s after the restart, longer than 10 s"
        )
        let composer = E2EHarness.composer(in: app)
        try check(composer.waitForExistence(timeout: 10), "composer missing after the return")
        try check(composer.isEnabled, "composer is still disabled after maxd came back")
    }

    /// The draft the loss must not wipe: it lives in the session, so it
    /// is still in the composer, ready to send offline.
    private static func assertDraft(_ text: String, in app: XCUIApplication) throws {
        try checkEqual(
            E2EHarness.composerText(in: app), text,
            "draft did not survive maxd going away"
        )
    }

    /// The message queued offline goes out once maxd is back: the
    /// "Waiting to send" caption leaves and the run it started finishes.
    /// The reply text is the fixture's one, already on screen from the
    /// first turn, so the round-trip is proven by the caption leaving
    /// and the run finishing with the composer empty: a post maxd never
    /// accepted would keep the caption, or put the text back in the
    /// composer for review instead.
    private static func awaitQueuedMessageSent(in app: XCUIApplication) throws {
        let waiting = E2EHarness.element(E2EHarness.ID.waitingToSend, in: app)
        try check(
            waiting.waitForNonExistence(timeout: 15),
            "offline message still waits to send after maxd came back. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        try awaitRunFinished(in: app)
        try checkEqual(
            E2EHarness.composerText(in: app), "",
            "draft came back into the composer; the queued send did not reach maxd"
        )
        let reply = E2EHarness.element(containingLabel: E2EHarness.expectedReplyText, in: app)
        try check(reply.exists, "scripted reply is gone after the return")
    }
}
