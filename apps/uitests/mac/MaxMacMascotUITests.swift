import XCTest

/// The Mac's mascot (tasks 537, 795, 854 and 897): in the chat while
/// the inspector is closed — centred above the quiet prompt of an
/// empty chat, at the top centre once it has messages, at the
/// Appearance size — and in the inspector header while it is open,
/// exactly one at a time. The rail's smaller mascot stands down
/// throughout, and the
/// inspector header shows no connection status while connected. Off
/// the chat, the rail avatar opens the avatar menu instead of
/// toggling the panel.
/// Each test also leaves a screenshot in the result bundle for the owner.
/// Every test skips when the runner passed no data directory.
final class MaxMacMascotUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// The empty chat, the panel, and then a chat with messages, in
    /// light mode. The mascot moves into the inspector header while
    /// the panel is open and returns to the chat when it closes, and
    /// moves to the top centre once a message lands, at the chosen
    /// size rather than the old 48 pt cap.
    @MainActor
    func testMascotMovesIntoTheInspectorHeader() throws {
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
        let inspectorMascot = E2EHarness.element(
            E2EHarness.ID.mascotInspectorHeader, in: app
        )
        XCTAssertTrue(
            inspectorMascot.waitForExistence(timeout: 10),
            "the mascot is not in the inspector header while the panel is open"
        )
        XCTAssertTrue(
            emptyChat.waitForNonExistence(timeout: 10),
            "the mascot shows in the empty chat and the inspector at once"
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
            inspectorMascot.waitForExistence(timeout: 10),
            "the mascot is not in the inspector header over a chat with messages"
        )
        XCTAssertTrue(
            header.waitForNonExistence(timeout: 10),
            "the mascot covers the transcript while the inspector is open"
        )
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.railAvatar, in: app).exists,
            "the rail mascot shows beside the inspector header's mascot"
        )
        attach(app, named: "mascot-chat-with-messages-panel-open")

        closeInspector(in: app)
        XCTAssertTrue(
            header.waitForExistence(timeout: 10),
            "the mascot did not return to the chat header after the panel closed"
        )
        XCTAssertTrue(
            inspectorMascot.waitForNonExistence(timeout: 10),
            "the mascot stayed in the inspector header after the panel closed"
        )
    }

    /// The same move in dark mode, so the mascot's disc and outline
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
            E2EHarness.element(E2EHarness.ID.mascotInspectorHeader, in: app)
                .waitForExistence(timeout: 10),
            "the mascot is not in the inspector header in dark mode"
        )
        XCTAssertTrue(
            emptyChat.waitForNonExistence(timeout: 10),
            "the mascot shows twice in dark mode while the inspector is open"
        )
        attach(app, named: "mascot-empty-chat-dark-panel-open")
    }

    /// The composer rim mini-mascot (task 898): absent with an empty
    /// composer, present and fully inside the window while typing,
    /// gone again once the text is cleared.
    @MainActor
    func testComposerMascotShowsOnlyWhileTyping() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.startNewChat(in: app)
        let composer = E2EHarness.composer(in: app)
        XCTAssertTrue(composer.waitForExistence(timeout: 20), "composer did not appear")
        let mascot = E2EHarness.element(E2EHarness.ID.composerMascot, in: app)
        XCTAssertFalse(mascot.exists, "composer mascot shows with an empty composer")

        E2EHarness.activate(composer)
        composer.typeText("Merhaba Max")
        XCTAssertTrue(
            mascot.waitForExistence(timeout: 10),
            "composer mascot did not appear while typing. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            app.windows.firstMatch.frame.contains(mascot.frame),
            "composer mascot frame \(mascot.frame) is clipped by the window \(app.windows.firstMatch.frame)"
        )
        attach(app, named: "composer-mascot-typing")

        composer.typeKey("a", modifierFlags: .command)
        composer.typeKey(.delete, modifierFlags: [])
        XCTAssertTrue(
            mascot.waitForNonExistence(timeout: 10),
            "composer mascot stayed after the text was cleared"
        )
    }

    /// Off the chat the rail avatar shows, and clicking it opens the
    /// avatar menu (Soul and Memory, background picker) rather than
    /// toggling the inspector; Soul and Memory opens the panel on its
    /// Memory segment. ⌘I still toggles the panel (task 854).
    @MainActor
    func testRailAvatarOpensTheAvatarMenu() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        // Soul and Memory opens the inspector only while maxd answers,
        // so wait for the connection before leaving the chat.
        E2EHarness.requireConnected(E2EHarness.composer(in: app), what: "the composer", in: app)
        E2EHarness.startNewChat(in: app)

        let feed = app.buttons[E2EHarness.ID.rail("feed")].firstMatch
        XCTAssertTrue(feed.waitForExistence(timeout: 20), "no Feed rail icon")
        E2EHarness.activate(feed)

        let avatar = E2EHarness.element(E2EHarness.ID.railAvatar, in: app)
        XCTAssertTrue(
            avatar.waitForExistence(timeout: 10),
            "the rail avatar does not show off the chat. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(avatar)

        let soulAndMemory = app.menuItems["avatar-menu-soul-and-memory"].firstMatch
        XCTAssertTrue(
            soulAndMemory.waitForExistence(timeout: 10),
            "clicking the rail avatar opened no avatar menu"
        )
        XCTAssertTrue(
            app.menuItems["avatar-menu-background"].firstMatch.exists,
            "the avatar menu has no background picker"
        )
        // Approvals joins the menu only while any wait (task 854);
        // none wait here, so no item. The waiting case is
        // MaxMacApprovalUITests.
        XCTAssertFalse(
            app.menuItems["avatar-menu-approvals"].firstMatch.exists,
            "the avatar menu offers Approvals with none waiting"
        )
        XCTAssertFalse(
            E2EHarness.element("inspector-header", in: app).exists,
            "clicking the rail avatar toggled the inspector instead of opening its menu"
        )
        attach(app, named: "rail-avatar-menu")

        E2EHarness.activate(soulAndMemory)
        XCTAssertTrue(
            E2EHarness.element("inspector-header", in: app).waitForExistence(timeout: 10),
            "Soul and Memory did not open the inspector"
        )
        let memorySegment = app.buttons["inspector-segment-memory"].firstMatch
        XCTAssertTrue(memorySegment.waitForExistence(timeout: 10), "no Memory segment")
        XCTAssertTrue(memorySegment.isSelected, "the inspector did not open on Memory")
        XCTAssertTrue(
            E2EHarness.element("memory-card-soul", in: app).waitForExistence(timeout: 10),
            "the Memory segment shows no Soul card"
        )

        // ⌘I still toggles the panel from off the chat.
        app.typeKey("i", modifierFlags: .command)
        XCTAssertTrue(
            E2EHarness.element("inspector-header", in: app).waitForNonExistence(timeout: 10),
            "⌘I did not close the inspector"
        )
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
