import XCTest

/// The Mac's one mascot (task 537): in the chat's inspector while that panel
/// is open, else in the chat column — centred above the quiet prompt of an
/// empty chat, and at the transcript's top once there is something to read.
/// Each test also leaves a screenshot in the result bundle for the owner.
/// Every test skips when the runner passed no data directory.
final class MaxMacMascotUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The empty chat, the panel, and then a chat with messages, in light
    /// mode. One mascot throughout: the chat's is gone while the panel has
    /// its own, and the panel's is gone once it closes.
    @MainActor
    func testMascotMovesBetweenTheInspectorAndTheChat() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.startNewChat(in: app)

        let emptyChat = E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 20),
            "the empty chat has no mascot above its prompt. Accessibility tree:\n\(app.debugDescription)"
        )
        attach(app, named: "mascot-empty-chat-panel-closed")

        openInspector(in: app)
        let inspector = E2EHarness.element(E2EHarness.ID.mascotInspector, in: app)
        XCTAssertTrue(
            inspector.waitForExistence(timeout: 10),
            "the open inspector shows no mascot. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            emptyChat.waitForNonExistence(timeout: 10),
            "the chat kept its mascot while the inspector showed one too"
        )
        attach(app, named: "mascot-empty-chat-panel-open")

        closeInspector(in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 10),
            "the mascot did not come back to the empty chat after the panel closed"
        )
        XCTAssertTrue(
            inspector.waitForNonExistence(timeout: 10),
            "the inspector kept its mascot after it closed"
        )

        E2EHarness.sendMessageAndAwaitReply(in: app)
        let transcript = E2EHarness.element(E2EHarness.ID.mascotChatTranscript, in: app)
        XCTAssertTrue(
            transcript.waitForExistence(timeout: 10),
            "a chat with messages has no mascot at the transcript's top. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app).exists,
            "a chat with messages still shows the empty chat's mascot"
        )
        attach(app, named: "mascot-chat-with-messages-panel-closed")
    }

    /// The same two places in dark mode, so the mascot's disc and outline
    /// are looked at in both appearances.
    @MainActor
    func testMascotFollowsTheInspectorInDarkMode() throws {
        let app = E2EHarness.launch(
            dataDirectory: try E2EHarness.requireDataDirectory(), dark: true
        )
        E2EHarness.startNewChat(in: app)
        XCTAssertTrue(
            E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app).waitForExistence(timeout: 20),
            "the empty chat has no mascot in dark mode. Accessibility tree:\n\(app.debugDescription)"
        )
        attach(app, named: "mascot-empty-chat-dark-panel-closed")

        openInspector(in: app)
        XCTAssertTrue(
            E2EHarness.element(E2EHarness.ID.mascotInspector, in: app).waitForExistence(timeout: 10),
            "the open inspector shows no mascot in dark mode"
        )
        XCTAssertTrue(
            E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app).waitForNonExistence(timeout: 10),
            "the chat kept its mascot while the inspector showed one too"
        )
        attach(app, named: "mascot-empty-chat-dark-panel-open")
    }

    // MARK: - Helpers

    @MainActor
    private func openInspector(in app: XCUIApplication) {
        let opener = app.buttons[E2EHarness.ID.showInspector].firstMatch
        XCTAssertTrue(opener.waitForExistence(timeout: 20), "no inspector toggle in the toolbar")
        E2EHarness.activate(opener)
    }

    @MainActor
    private func closeInspector(in app: XCUIApplication) {
        let closer = app.buttons[E2EHarness.ID.hideInspector].firstMatch
        XCTAssertTrue(closer.waitForExistence(timeout: 10), "no inspector toggle to close the panel")
        E2EHarness.activate(closer)
    }

    /// Keeps a screenshot of the window in the result bundle under `name`,
    /// so the run shows the mascot's place without a Mac UI test on the
    /// owner's machine.
    @MainActor
    private func attach(_ app: XCUIApplication, named name: String) {
        let attachment = XCTAttachment(screenshot: app.windows.firstMatch.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
