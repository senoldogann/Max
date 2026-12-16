import XCTest

/// The Mac's mascot (tasks 537, 795 and 854): always in the chat —
/// centred above the quiet prompt of an empty chat, at the top centre
/// once it has messages, at the Appearance size — inspector open or
/// closed. The rail's smaller mascot stands down throughout, and the
/// inspector header shows no connection status while connected.
/// Each test also leaves a screenshot in the result bundle for the owner.
/// Every test skips when the runner passed no data directory.
final class MaxMacMascotUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The empty chat, the panel, and then a chat with messages, in
    /// light mode. The mascot stays in the chat while the panel opens
    /// and closes, and moves to the top centre once a message lands,
    /// at the chosen size rather than the old 48 pt cap.
    @MainActor
    func testMascotStaysInTheChatWithTheInspectorOpen() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.startNewChat(in: app)

        let emptyChat = E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 20),
            "the empty chat has no mascot above its prompt. Accessibility tree:\n\(app.debugDescription)"
        )
        attach(app, named: "mascot-empty-chat-panel-closed")
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.railAvatar, in: app).exists,
            "the rail mascot shows beside the empty chat's mascot"
        )

        openInspector(in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 10),
            "the mascot left the empty chat while the inspector opened"
        )
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.inspectorStatus, in: app).exists,
            "the inspector header shows a connection status while connected"
        )
        attach(app, named: "mascot-empty-chat-panel-open")

        closeInspector(in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 10),
            "the mascot left the empty chat after the panel closed"
        )

        try E2EHarness.sendMessageAndAwaitReply(in: app)
        XCTAssertTrue(
            emptyChat.waitForNonExistence(timeout: 10),
            "a chat with messages still shows the empty chat's centre mascot"
        )
        let header = E2EHarness.element(E2EHarness.ID.mascotChatHeader, in: app)
        XCTAssertTrue(
            header.waitForExistence(timeout: 10),
            "a chat with messages shows no top-centre mascot"
        )
        // The default Appearance size is 80 pt; the old clamp held the
        // frame at 48. The frame follows the chosen size (task 854).
        XCTAssertGreaterThan(
            header.frame.height, 48,
            "the chat header mascot is still capped at the old bar height"
        )
        openInspector(in: app)
        XCTAssertTrue(
            header.waitForExistence(timeout: 10),
            "the mascot left the chat header while the inspector opened"
        )
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.railAvatar, in: app).exists,
            "the rail mascot shows beside the chat header's mascot"
        )
        attach(app, named: "mascot-chat-with-messages-panel-open")
    }

    /// The same place in dark mode, so the mascot's disc and outline
    /// are looked at in both appearances.
    @MainActor
    func testMascotStaysInTheChatInDarkMode() throws {
        let app = E2EHarness.launch(
            dataDirectory: try E2EHarness.requireDataDirectory(), dark: true
        )
        E2EHarness.startNewChat(in: app)
        let emptyChat = E2EHarness.element(E2EHarness.ID.mascotChatEmpty, in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 20),
            "the empty chat has no mascot in dark mode. Accessibility tree:\n\(app.debugDescription)"
        )
        attach(app, named: "mascot-empty-chat-dark-panel-closed")

        openInspector(in: app)
        XCTAssertTrue(
            emptyChat.waitForExistence(timeout: 10),
            "the mascot left the empty chat in dark mode while the inspector opened"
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
