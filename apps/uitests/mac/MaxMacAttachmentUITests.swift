import XCTest

/// Mac attachments (task 574): the shared flows seed a message with
/// an image or a video through the API and open it full screen. Guarded by
/// `MAX_E2E_ATTACHMENTS=1`; see `AttachmentFlow`.
final class MaxMacAttachmentUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSeededImageOpensInViewer() async throws {
        try await AttachmentFlow.run()
    }

    @MainActor
    func testSeededVideoPlaysAndExpands() async throws {
        try await AttachmentFlow.runVideo()
    }
}
