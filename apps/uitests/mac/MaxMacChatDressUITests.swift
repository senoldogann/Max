import AppKit
import XCTest

/// Mac chat dress (task 263, redesign step 2): send a message, hover the
/// reply bubble, and copy it from the hover actions. Identifiers and the
/// pasteboard only, never visible words. The bubble radius, composer pill
/// and date separator dress is the screenshot check t3 runs on the Mac;
/// this test pins the behavior.
final class MaxMacChatDressUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSendThenHoverCopyCopiesTheReply() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        try E2EHarness.sendMessageAndAwaitReply(in: app)

        // The reply's bubble, by the part identifier the bubble sets: the
        // last part in the transcript, since the Mac suite shares one maxd
        // and earlier replies may already be on screen.
        let parts = app.descendants(matching: .any).matching(identifier: "chat-message-part")
        XCTAssertTrue(parts.firstMatch.waitForExistence(timeout: 10), "reply bubble did not appear")
        let reply = parts.element(boundBy: parts.count - 1)

        // Hovering the bubble shows its actions beside it.
        reply.hover()
        // Every message carries its own copy button (in an overlay beside
        // the bubble, not inside the part, so it cannot be scoped to it);
        // the hovered reply is the newest message, so its copy is the last.
        let copies = app.buttons.matching(identifier: "chat-message-hover-copy")
        XCTAssertTrue(copies.firstMatch.waitForExistence(timeout: 5), "hover copy did not appear")
        let copy = copies.element(boundBy: copies.count - 1)
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true"), object: copy)
        XCTAssertEqual(
            XCTWaiter.wait(for: [hittable], timeout: 5), .completed,
            "hover copy never became hittable after hovering the reply")

        // The ellipsis menu stands beside copy, holding the rest. A SwiftUI
        // Menu may expose either a button or a menu button depending on its style.
        let menus = app.descendants(matching: .any).matching(identifier: "chat-message-hover-menu")
        XCTAssertTrue(
            menus.firstMatch.waitForExistence(timeout: 5),
            "hover ellipsis menu missing beside copy")
        XCTAssertTrue(
            menus.element(boundBy: menus.count - 1).isHittable,
            "the hovered reply's ellipsis menu is not shown")

        NSPasteboard.general.clearContents()
        copy.click()
        XCTAssertEqual(
            NSPasteboard.general.string(forType: .string),
            E2EHarness.expectedReplyText,
            "hover copy did not put the reply text on the pasteboard")
    }
}
