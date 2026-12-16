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
        // Wait out the part reveal: a further part follows within
        // the reveal delay (at most 1.5 s), so a count unchanged
        // for longer than that is the whole reply (task 922).
        var count = parts.count
        var stableSince = Date()
        while Date().timeIntervalSince(stableSince) < 3.5 {
            Thread.sleep(forTimeInterval: 0.25)
            if parts.count != count {
                count = parts.count
                stableSince = Date()
            }
        }
        try check(count <= 3, "long reply arrived as \(count) part bubbles, more than 3")

        // Task 922: reopening mounts the reply as history, whole at
        // once — the first part count seen is the final one, never
        // one part retracting into a replayed reveal.
        app.terminate()
        app.launch()
        #if os(iOS)
            let record = app.buttons[E2EHarness.ID.record]
            try check(record.waitForExistence(timeout: 20), "chat did not reopen")
        #else
            try check(
                E2EHarness.composer(in: app).waitForExistence(timeout: 20),
                "chat did not reopen")
        #endif
        try check(parts.firstMatch.waitForExistence(timeout: 10), "reply history did not load")
        // The lazy stack materializes only near the viewport, so
        // the count itself depends on scroll position; what must
        // not happen is growth — a replayed reveal adds parts.
        let reopenedCount = parts.count
        var grew = false
        let deadline = Date().addingTimeInterval(3.5)
        while Date() < deadline {
            Thread.sleep(forTimeInterval: 0.25)
            if parts.count > reopenedCount { grew = true }
        }
        try check(!grew, "reopened reply replayed its part reveal")
        try check(parts.count <= count, "reopened reply grew past \(count) parts")

        #if os(iOS)
            // Task 790, owner's phone: even the first vertical drag on a
            // reply must scroll. The fixture is reopened as history
            // above, so neither the keyboard nor a late part moves it.
            let last = parts.element(boundBy: parts.count - 1)
            try check(last.wait(for: \.isHittable, toEqual: true, timeout: 10), "reply end not visible")
            let owner = app.descendants(matching: .any)
                .matching(NSPredicate(format: "identifier BEGINSWITH %@", "chat-owner-message-")).firstMatch
            try check(!owner.exists || !owner.isHittable, "long reply did not overflow this phone")
            last.swipeDown(velocity: .fast)
            try check(owner.wait(for: \.isHittable, toEqual: true, timeout: 5), "swipe did not reveal the prompt")
            try check(!E2EHarness.element(E2EHarness.ID.replyChip, in: app).exists, "scroll triggered Reply")
        #endif
        try checkPlainPreview(in: app)
    }

    /// Task 899: Activity used to expose bold markers. Find the stored
    /// fixture payload by id and number, not by translated interface copy.
    @MainActor
    private static func checkPlainPreview(in app: XCUIApplication) throws {
        #if os(iOS)
            let opener = app.buttons[E2EHarness.ID.openProfile].firstMatch
            E2EHarness.requireConnected(opener, what: "the profile opener", in: app)
            E2EHarness.activate(opener)
            let profile = app.buttons[E2EHarness.ID.openProfileMenuItem].firstMatch
            if profile.waitForExistence(timeout: 3) { E2EHarness.activate(profile) }
            let activity = app.buttons["profile-segment-activity"].firstMatch
            try check(activity.waitForExistence(timeout: 10), "no Activity segment")
            E2EHarness.activate(activity)
        #else
            E2EHarness.openRailDestination("activity", in: app)
        #endif
        let fixture = NSPredicate(
            format: "identifier == %@ AND label CONTAINS %@", E2EHarness.ID.activityRow, "899"
        )
        let row = app.buttons.matching(fixture).firstMatch
        try check(row.waitForExistence(timeout: 20), "activity row did not retain the reply")
        try check(!row.label.contains("**"), "activity preview leaked Markdown")
    }
}
