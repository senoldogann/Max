import XCTest

/// Replying to a message (task 275), shared by the Mac and iOS suites:
/// send one message against the chat fixture, start a reply to Max's
/// answer the platform's way, and send it, counting only accessibility
/// identifiers. The iPhone swipes the bubble right; the Mac presses
/// Command-R for the most recent message, closes the focus layer to
/// the chip, clears it, and starts again from the right-click menu's
/// Reply. Either way the focus layer (task 926) opens on the quoted
/// message, closing drops back to the armed chip, tapping the chip
/// reopens the layer, and sending from it draws the quote inset.
/// Checks throw through `check(_:_:)`, so the flow ends at its first
/// failure (task 476).
enum ReplyGestureFlow {

    @MainActor
    static func run() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        // The answer's text can show while it still streams, when Reply
        // is not offered yet; the mic returning says the run finished.
        try check(
            app.buttons[E2EHarness.ID.record].waitForExistence(timeout: 15),
            "run did not finish")

        // Max's answer, the last part bubble in the transcript: earlier
        // tests may share this maxd and leave replies above it.
        let parts = app.descendants(matching: .any).matching(identifier: "chat-message-part")
        try check(parts.firstMatch.waitForExistence(timeout: 10), "reply bubble did not appear")
        let reply = parts.element(boundBy: parts.count - 1)
        let chip = E2EHarness.element(E2EHarness.ID.replyChip, in: app)
        let layer = E2EHarness.element(E2EHarness.ID.replyFocusLayer, in: app)
        let layerClose = E2EHarness.element(E2EHarness.ID.replyFocusClose, in: app)

        #if os(iOS)
            // Swipe right on the bubble, past the arm threshold.
            let start = reply.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5))
            let end = reply.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5))
            start.press(forDuration: 0.1, thenDragTo: end)
        #else
            // Command-R replies to the most recent message; the hidden
            // shortcut button names itself by identifier and is enabled
            // exactly while a message can be replied to.
            let shortcut = E2EHarness.element(E2EHarness.ID.replyShortcut, in: app)
            try check(shortcut.waitForExistence(timeout: 5), "reply shortcut missing")
            try check(shortcut.isEnabled, "reply shortcut disabled with a reply on screen")
            app.typeKey("r", modifierFlags: .command)
            try check(layer.waitForExistence(timeout: 5), "layer did not appear after Command-R")

            // Close it to the chip, clear the chip, then start again
            // from the right-click menu.
            E2EHarness.activate(layerClose)
            try check(chip.waitForExistence(timeout: 5), "chip did not appear after closing")
            E2EHarness.activate(E2EHarness.element(E2EHarness.ID.replyChipClear, in: app))
            let cleared = XCTNSPredicateExpectation(
                predicate: NSPredicate(format: "exists == false"), object: chip)
            try checkEqual(
                XCTWaiter.wait(for: [cleared], timeout: 5), .completed,
                "chip stayed after its clear button")
            reply.rightClick()
            let menuReply = app.menuItems[E2EHarness.ID.messageReply].firstMatch
            try check(menuReply.waitForExistence(timeout: 5), "menu Reply missing")
            menuReply.click()
        #endif

        // Closing keeps the reply armed as the chip; a tap reopens.
        try check(layer.waitForExistence(timeout: 5), "reply focus layer did not appear")
        let quoted = E2EHarness.element(E2EHarness.ID.replyFocusMessage, in: app)
        try check(quoted.waitForExistence(timeout: 5), "quoted message did not appear")
        E2EHarness.activate(layerClose)
        try check(chip.waitForExistence(timeout: 5), "chip did not appear after closing")
        E2EHarness.activate(chip)
        try check(layer.waitForExistence(timeout: 5), "layer did not reopen from the chip")

        // Send the reply from the layer; it and the chip leave, the
        // quote inset stays.
        let composer = E2EHarness.composer(in: app)
        E2EHarness.activate(composer)
        composer.typeText(E2EHarness.outgoingText)
        let send = app.buttons[E2EHarness.ID.send]
        try check(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)

        let quote = E2EHarness.element(E2EHarness.ID.replyQuote, in: app)
        try check(quote.waitForExistence(timeout: 20), "quote inset did not appear")
        let chipGone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: chip)
        try checkEqual(
            XCTWaiter.wait(for: [chipGone], timeout: 5), .completed,
            "chip stayed after the reply was sent")
        let layerGone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: layer)
        try checkEqual(
            XCTWaiter.wait(for: [layerGone], timeout: 5), .completed,
            "layer stayed after the reply was sent")
    }
}
