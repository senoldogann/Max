import XCTest

/// The left-edge swipe (task 927): a drag starting at the screen's left
/// edge opens the drawer, a drag on the strip beside it closes it, and
/// a drag starting on a message bubble still starts a reply instead.
final class MaxIOSDrawerEdgeUITests: XCTestCase {

    override func setUpWithError() throws { continueAfterFailure = false }

    @MainActor
    func testEdgeDragOpensDrawerAndBubbleDragReplies() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        try E2EHarness.sendMessageAndAwaitReply(in: app)
        // The mic returning says the run finished and Reply is offered.
        try check(app.buttons[E2EHarness.ID.record].waitForExistence(timeout: 15), "run did not finish")

        func drag(from start: CGVector, to end: CGVector) {
            app.coordinate(withNormalizedOffset: start)
                .press(forDuration: 0.1, thenDragTo: app.coordinate(withNormalizedOffset: end))
        }
        // From the left edge, past a third of the drawer's width.
        drag(from: CGVector(dx: 0.01, dy: 0.5), to: CGVector(dx: 0.7, dy: 0.5))
        let chatTab = app.buttons[E2EHarness.ID.drawerTab("chat")].firstMatch
        try check(chatTab.waitForExistence(timeout: 5), "edge drag did not open the drawer")
        try check(chatTab.isHittable, "drawer row is not hittable after the edge drag")

        // Left on the strip beside the drawer closes it again.
        drag(from: CGVector(dx: 0.95, dy: 0.5), to: CGVector(dx: 0.3, dy: 0.5))
        let closed = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: chatTab)
        try checkEqual(XCTWaiter.wait(for: [closed], timeout: 5), .completed, "strip drag did not close it")

        // The same rightward drag on the bubble replies; the drawer stays shut.
        let parts = app.descendants(matching: .any).matching(identifier: "chat-message-part")
        try check(parts.firstMatch.waitForExistence(timeout: 10), "reply bubble did not appear")
        let reply = parts.element(boundBy: parts.count - 1)
        reply.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5))
            .press(forDuration: 0.1, thenDragTo: reply.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)))
        let layer = E2EHarness.element(E2EHarness.ID.replyFocusLayer, in: app)
        try check(layer.waitForExistence(timeout: 5), "bubble drag did not start a reply")
        try check(!chatTab.exists, "bubble drag opened the drawer")
    }
}
