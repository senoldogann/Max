import Foundation
import XCTest

/// The long-chat send flow (task 881), shared by the Mac and iOS suites.
/// Owner's iPhone: right after a send in a chat of 109 messages, the
/// reply arrived and the transcript showed only empty space until the
/// owner scrolled. The flow seeds 108 messages over the API, sends one
/// more from the composer, waits until maxd stores the reply, and checks
/// that the reply's part is on screen. Guarded by `MAX_E2E_LONG_CHAT=1`,
/// because the seed consumes the long-chat fixture's turns;
/// `run-ui-tests.sh` arranges that phase on a fresh maxd. Checks throw
/// through `check(_:_:)`, so the flow ends at its first failure.
enum LongChatSendFlow {
    /// Seeded owner messages; each gets one scripted reply.
    static let seededTurns = 54
    /// The start of the fixture's last reply (`fixtures/long-chat.json`):
    /// fixture data, not a localized string.
    static let replyPrefix = "Tamam, yarın sabah dokuzda"

    @MainActor
    static func run() async throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_LONG_CHAT"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_LONG_CHAT is not 1; no long-chat-fixture maxd was arranged "
                + "(run-ui-tests.sh runs that phase; see apps/uitests/README.md)."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let seed = try LongChatSeed(dataDirectory: dataDirectory)
        let conversationID = try await seed.seed(turns: seededTurns)

        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let composer = E2EHarness.composer(in: app)
        try check(composer.waitForExistence(timeout: 20), "composer did not appear")
        let parts = app.descendants(matching: .any).matching(identifier: "chat-message-part")
        try check(parts.firstMatch.waitForExistence(timeout: 20), "the seeded chat did not load")
        E2EHarness.activate(composer)
        composer.typeText(E2EHarness.outgoingText)
        let send = app.buttons[E2EHarness.ID.send]
        try check(send.waitForExistence(timeout: 5), "send button missing")
        E2EHarness.activate(send)

        try await seed.awaitMessages(conversationID: conversationID, count: seededTurns * 2 + 2)
        let reply = parts.matching(NSPredicate(format: "label BEGINSWITH %@", replyPrefix)).firstMatch
        let shown = reply.wait(for: \.isHittable, toEqual: true, timeout: 10)
        // Let the pop-in and any late layout settle before judging the
        // screen the owner is left with.
        try await Task.sleep(for: .seconds(2))
        attachScreenshot(of: app, named: "task-881-after-reply")
        try check(shown && reply.isHittable, "the reply is not on screen after a send in a long chat")
    }

    @MainActor
    private static func attachScreenshot(of app: XCUIApplication, named name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        XCTContext.runActivity(named: name) { $0.add(attachment) }
    }
}
