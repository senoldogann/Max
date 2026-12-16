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

        // The owner's bubble reserves no action row under it (task 796
        // follow-up): the reply follows it by the transcript spacing
        // alone, not spacing plus a row.
        let owners = app.descendants(matching: .any).matching(
            NSPredicate(format: "identifier BEGINSWITH %@", "chat-owner-message-"))
        XCTAssertTrue(owners.firstMatch.waitForExistence(timeout: 5), "owner bubble did not appear")
        let owner = owners.element(boundBy: owners.count - 1)
        XCTAssertLessThanOrEqual(
            reply.frame.minY - owner.frame.maxY, 20,
            "an action row is reserved under the owner bubble")

        // Hovering the owner bubble shows its actions beside it, over
        // the column's empty side, and shifts nothing. Every message
        // carries its own copy button (not inside the part, so it
        // cannot be scoped to it); the reply is the newest message, so
        // its copy is the last and the owner's the one before it.
        let copies = app.buttons.matching(identifier: "chat-message-hover-copy")
        XCTAssertTrue(copies.firstMatch.waitForExistence(timeout: 5), "hover copy did not appear")
        XCTAssertGreaterThanOrEqual(copies.count, 2, "owner and reply copies did not both appear")
        let ownerCopy = copies.element(boundBy: copies.count - 2)
        let ownerFrame = owner.frame
        let replyFrame = reply.frame
        owner.hover()
        let ownerHittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true"), object: ownerCopy)
        XCTAssertEqual(
            XCTWaiter.wait(for: [ownerHittable], timeout: 5), .completed,
            "owner hover copy never became hittable after hovering the owner bubble")
        XCTAssertLessThanOrEqual(
            ownerCopy.frame.maxX, owner.frame.minX + 1,
            "owner hover copy is not beside the owner bubble")
        XCTAssertEqual(
            ownerCopy.frame.minY, owner.frame.minY, accuracy: 2,
            "owner hover copy is not beside the top of the owner bubble")
        XCTAssertEqual(owner.frame.minY, ownerFrame.minY, accuracy: 1, "owner bubble shifted")
        XCTAssertEqual(reply.frame.minY, replyFrame.minY, accuracy: 1, "reply shifted")

        // Hovering the reply shows its actions under it (task 796).
        reply.hover()
        let copy = copies.element(boundBy: copies.count - 1)
        let hittable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isHittable == true"), object: copy)
        XCTAssertEqual(
            XCTWaiter.wait(for: [hittable], timeout: 5), .completed,
            "hover copy never became hittable after hovering the reply")

        // The row sits under the reply's text, left-aligned with it,
        // and revealing it shifted nothing: the reply kept its place.
        XCTAssertGreaterThanOrEqual(
            copy.frame.minY, reply.frame.maxY - 1,
            "hover copy is not under the reply text")
        XCTAssertEqual(
            copy.frame.minX, reply.frame.minX, accuracy: 2,
            "hover copy is not left-aligned with the reply text")

        // The ellipsis menu stands beside copy in the same row, holding
        // the rest. A SwiftUI Menu may expose either a button or a menu
        // button depending on its style.
        let menus = app.descendants(matching: .any).matching(identifier: "chat-message-hover-menu")
        XCTAssertTrue(
            menus.firstMatch.waitForExistence(timeout: 5),
            "hover ellipsis menu missing beside copy in the row")
        XCTAssertTrue(
            menus.element(boundBy: menus.count - 1).isHittable,
            "the hovered reply's ellipsis menu is not shown")
        XCTAssertEqual(
            menus.element(boundBy: menus.count - 1).frame.minY, copy.frame.minY,
            accuracy: 2, "hover ellipsis menu is not in the row under the reply")

        NSPasteboard.general.clearContents()
        copy.click()
        XCTAssertEqual(
            NSPasteboard.general.string(forType: .string),
            E2EHarness.expectedReplyText,
            "hover copy did not put the reply text on the pasteboard")
    }
}
