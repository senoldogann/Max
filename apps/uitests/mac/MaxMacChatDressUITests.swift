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
        E2EHarness.sendMessageAndAwaitReply(in: app)

        // The reply's bubble, by the part identifier the bubble sets.
        let reply = app.descendants(matching: .any)["chat-message-part"].firstMatch
        XCTAssertTrue(reply.waitForExistence(timeout: 10), "reply bubble did not appear")

        // Hovering the bubble shows its actions beside it; the copy
        // button is the one for this reply, the newest message.
        reply.hover()
        // Every message carries its own copy button; the reply's is the
        // last one in the transcript.
        let copies = app.buttons.matching(identifier: "chat-message-hover-copy")
        let copy = copies.element(boundBy: copies.count - 1)
        XCTAssertTrue(copy.waitForExistence(timeout: 5), "hover copy did not appear")
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true"), object: copy)
        XCTAssertEqual(
            XCTWaiter.wait(for: [hittable], timeout: 5), .completed,
            "hover copy never became hittable after hovering the reply")

        // The ellipsis menu stands beside copy, holding the rest.
        XCTAssertTrue(
            app.buttons["chat-message-hover-menu"].firstMatch.exists,
            "hover ellipsis menu missing beside copy")

        NSPasteboard.general.clearContents()
        copy.click()
        XCTAssertEqual(
            NSPasteboard.general.string(forType: .string),
            E2EHarness.expectedReplyText,
            "hover copy did not put the reply text on the pasteboard")
    }
}
