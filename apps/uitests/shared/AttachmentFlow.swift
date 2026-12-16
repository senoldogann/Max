import XCTest

/// The attachment flows (task 574), shared by the Mac and iOS suites:
/// seed a chat whose owner message carries an image or a video through
/// the API (`AttachmentAPI`), launch onto it, and open it full screen.
/// Guarded by `MAX_E2E_ATTACHMENTS=1`, because seeding consumes one
/// scripted turn and leaves a chat behind, so it needs a fresh maxd on
/// the chat fixture of its own, per platform; `run-ui-tests.sh` arranges
/// that phase after bubbles (see apps/uitests/README.md).
enum AttachmentFlow {

    @MainActor
    private static func requirePhase() throws -> String {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_ATTACHMENTS"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_ATTACHMENTS is not 1; no attachments-phase maxd was arranged "
                + "(see apps/uitests/README.md)."
        )
        return try E2EHarness.requireDataDirectory()
    }

    /// One element that must appear, with the tree in the failure.
    @MainActor
    private static func assertAppears(
        _ identifier: String, in app: XCUIApplication, timeout: TimeInterval = 10,
        _ message: String
    ) {
        XCTAssertTrue(
            E2EHarness.element(identifier, in: app).waitForExistence(timeout: timeout),
            "\(message) (\(identifier)). Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Closes a viewer by its close control and waits it out.
    @MainActor
    private static func closeViewer(
        _ viewer: String, close: String, in app: XCUIApplication
    ) {
        E2EHarness.activate(E2EHarness.element(close, in: app))
        let closed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"),
            object: E2EHarness.element(viewer, in: app)
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [closed], timeout: 10), .completed,
            "the viewer stayed open after its close control"
        )
    }

    @MainActor
    static func run() async throws {
        let dataDirectory = try requirePhase()
        let api = try AttachmentAPI()
        let conversationID = try await api.createConversation()
        let attachmentID = try await api.uploadImage(conversationID: conversationID)
        try await api.sendMessage(
            conversationID: conversationID, attachmentID: attachmentID
        )

        // The seeded chat is the newest with messages, so the launch
        // reopens it; the wait covers the first sync replacing any
        // cached chat an earlier phase left on this machine.
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        // A stored image draws once, as its picture (task 623's shared
        // view and viewer, opened and closed in the pictures phase),
        // never also as an attachment thumbnail: found at the merge of
        // task 574 with 623, where the bubble drew it twice.
        assertAppears(
            E2EHarness.ID.messagePicture, in: app, timeout: 30,
            "the seeded message's picture never appeared"
        )
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.messageImage, in: app).exists,
            "the seeded image was drawn twice. Accessibility tree:\n\(app.debugDescription)"
        )
        // Task 903: the sent photo is a tile above the text bubble,
        // never inside it: the tiles container exists, the picture is
        // not a descendant of the owner bubble element, it sits above
        // the bubble, and its long side is at most 160 pt.
        assertAppears(
            E2EHarness.ID.messagePhotoTiles, in: app,
            "the sent photo has no tiles container above the bubble"
        )
        let picture = E2EHarness.element(E2EHarness.ID.messagePicture, in: app)
        let bubble = app.descendants(matching: .any).matching(
            NSPredicate(format: "identifier BEGINSWITH %@", "chat-owner-message-")
        ).firstMatch
        XCTAssertTrue(
            bubble.waitForExistence(timeout: 10),
            "the owner text bubble never appeared. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(
            bubble.descendants(matching: .any)
                .matching(identifier: E2EHarness.ID.messagePicture).firstMatch.exists,
            "the sent photo tile is inside the text bubble"
        )
        XCTAssertLessThanOrEqual(
            picture.frame.maxY, bubble.frame.minY + 1,
            "the sent photo tile is not above the text bubble"
        )
        // The seeded photo is 800x600, so the tile is the full
        // 160 pt wide and 120 pt tall, not a small picture's size.
        XCTAssertEqual(
            picture.frame.width, 160, accuracy: 1,
            "the sent photo tile is not 160 pt on its long side"
        )
        XCTAssertEqual(
            picture.frame.height, 120, accuracy: 1,
            "the sent photo tile did not keep the photo's aspect"
        )
        // The engine lists `attachments`, so the composer's plus shows.
        // Looked up as any element: on the Mac the plus is a Menu, not
        // a Button, in the accessibility tree.
        assertAppears(E2EHarness.ID.attach, in: app, "no attach button in the composer")
    }

    /// The video flow (task 574 patch B): seed a video message,
    /// play it inline in the bubble, expand it to the full-screen
    /// player, and close it. Seeding consumes a scripted turn of
    /// its own, like the image flow.
    @MainActor
    static func runVideo() async throws {
        let dataDirectory = try requirePhase()
        let api = try AttachmentAPI()
        let conversationID = try await api.createConversation()
        let attachmentID = try await api.uploadVideo(conversationID: conversationID)
        try await api.sendMessage(
            conversationID: conversationID, attachmentID: attachmentID,
            text: "E2E videosu"
        )

        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        assertAppears(
            E2EHarness.ID.messageVideo, in: app, timeout: 30,
            "the seeded message's video never appeared"
        )
        assertAppears(E2EHarness.ID.attach, in: app, "no attach button in the composer")
        // Appearing downloads nothing: the placeholder is up and
        // no player exists until the tap.
        XCTAssertFalse(
            E2EHarness.element(E2EHarness.ID.messageVideoPlayer, in: app).exists,
            "a player existed before the tap; appearing must not download the video"
        )

        // The tap downloads and plays inline: the player surface
        // exists only from then on, past the clip's end too.
        E2EHarness.activate(E2EHarness.element(E2EHarness.ID.messageVideo, in: app))
        assertAppears(
            E2EHarness.ID.messageVideoPlayer, in: app, timeout: 15,
            "tapping the video did not start the inline player"
        )
        assertAppears(
            E2EHarness.ID.videoExpand, in: app, timeout: 5,
            "the video has no expand control"
        )
        E2EHarness.activate(E2EHarness.element(E2EHarness.ID.videoExpand, in: app))
        assertAppears(
            E2EHarness.ID.videoViewer, in: app, "expanding did not open the player"
        )
        for identifier in [E2EHarness.ID.videoShare, E2EHarness.ID.videoClose] {
            assertAppears(identifier, in: app, timeout: 5, "the player has no control")
        }
        closeViewer(E2EHarness.ID.videoViewer, close: E2EHarness.ID.videoClose, in: app)
    }
}
