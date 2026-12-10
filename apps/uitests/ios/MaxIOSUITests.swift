import XCTest

/// iOS end-to-end flows against a real local maxd with the scripted
/// provider (task 91, slice 2).
///
/// No pairing in the Simulator: it shares the Mac's loopback and
/// filesystem, so the app reads the local device token from the
/// `MAX_DATA_DIR` the harness passes at launch and connects to maxd
/// directly (`IOSConnection`). A device build has no such path and shows
/// the pairing screen instead; these tests run in the Simulator only.
/// Every test skips when the runner passed no data directory.
final class MaxIOSUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Chat send and reply: type in the composer, tap send, and the
    /// scripted provider's reply bubble appears.
    @MainActor
    func testChatSendAndScriptedReply() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        E2EHarness.sendMessageAndAwaitReply(in: app)
    }

    /// The same launch with the app pinned to dark appearance through its
    /// own appearance choice. This only proves the app launches and
    /// reaches the composer in dark mode; it does not screenshot-verify
    /// the palette, and it does not change the simulator's appearance.
    @MainActor
    func testChatLaunchesInDarkMode() throws {
        let app = E2EHarness.launch(
            dataDirectory: try E2EHarness.requireDataDirectory(), dark: true
        )
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear in dark mode"
        )
    }
}
