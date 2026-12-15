import XCTest

/// The long-reply bubbles flow (task 575), shared by the Mac and iOS
/// suites: send one message against the long-reply fixture and count the
/// reply's part bubbles by accessibility identifier, never by words.
/// Guarded by `MAX_E2E_BUBBLES=1`, because the fixture's scripted turn is
/// a three-paragraph reply the shared chat fixture does not have;
/// `run-ui-tests.sh` arranges that phase on a fresh maxd. Checks throw
/// through `check(_:_:)`, so the flow ends at its first failure (task 476).
enum ReplyBubblesFlow {

    @MainActor
    static func run() throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_BUBBLES"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_BUBBLES is not 1; no long-reply-fixture maxd was arranged "
                + "(run-ui-tests.sh runs that phase; see apps/uitests/README.md)."
        )
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        let composer = E2EHarness.composer(in: app)
        try check(composer.waitForExistence(timeout: 20), "composer did not appear")
        E2EHarness.activate(composer)
        composer.typeText(E2EHarness.outgoingText)
        let send = app.buttons[E2EHarness.ID.send]
        try check(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)

        // The fixture reply is about 1,800 characters in three
        // paragraphs: longer than one screen on either platform, so it
        // arrives as two or three part bubbles (the Mac's screen holds
        // more), one after another behind the typing dots.
        let parts = app.descendants(matching: .any).matching(identifier: "chat-message-part")
        let splitParts = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "count >= 2"), object: parts)
        try checkEqual(
            XCTWaiter.wait(for: [splitParts], timeout: 20), .completed,
            "long reply did not arrive as part bubbles; saw \(parts.count)")
        let count = parts.count
        try check(count <= 3, "long reply arrived as \(count) part bubbles, more than 3")
    }
}
