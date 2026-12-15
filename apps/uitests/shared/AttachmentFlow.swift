import XCTest

/// The image-attachment flow (task 574), shared by the Mac and iOS suites:
/// seed a chat whose owner message carries an image through the API
/// (`AttachmentAPI`), launch onto it, and open the image in the viewer.
/// Guarded by `MAX_E2E_ATTACHMENTS=1`, because seeding consumes one
/// scripted turn and leaves a chat behind, so it needs a fresh maxd on
/// the chat fixture of its own, per platform; `run-ui-tests.sh` arranges
/// that phase after bubbles (see apps/uitests/README.md).
enum AttachmentFlow {

    @MainActor
    static func run() async throws {
        let flag = ProcessInfo.processInfo.environment["MAX_E2E_ATTACHMENTS"] ?? ""
        try XCTSkipUnless(
            flag == "1",
            "MAX_E2E_ATTACHMENTS is not 1; no attachments-phase maxd was arranged "
                + "(see apps/uitests/README.md)."
        )
        let dataDirectory = try E2EHarness.requireDataDirectory()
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
        let image = E2EHarness.element(E2EHarness.ID.messageImage, in: app)
        XCTAssertTrue(
            image.waitForExistence(timeout: 30),
            "the seeded message's image (\(E2EHarness.ID.messageImage)) never appeared. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        // The engine lists `attachments`, so the composer's plus shows.
        // Looked up as any element: on the Mac the plus is a Menu, not
        // a Button, in the accessibility tree.
        let attach = E2EHarness.element(E2EHarness.ID.attach, in: app)
        XCTAssertTrue(
            attach.waitForExistence(timeout: 10),
            "no attach button (\(E2EHarness.ID.attach)) in the composer. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )

        E2EHarness.activate(image)
        let viewer = E2EHarness.element(E2EHarness.ID.mediaViewer, in: app)
        XCTAssertTrue(
            viewer.waitForExistence(timeout: 10),
            "tapping the image did not open the viewer (\(E2EHarness.ID.mediaViewer)). "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        for identifier in [
            E2EHarness.ID.mediaSave, E2EHarness.ID.mediaShare, E2EHarness.ID.mediaClose,
        ] {
            XCTAssertTrue(
                E2EHarness.element(identifier, in: app).waitForExistence(timeout: 5),
                "the viewer has no \(identifier). "
                    + "Accessibility tree:\n\(app.debugDescription)"
            )
        }

        E2EHarness.activate(E2EHarness.element(E2EHarness.ID.mediaClose, in: app))
        let closed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: viewer
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [closed], timeout: 10), .completed,
            "the viewer stayed open after its close control"
        )
    }
}
