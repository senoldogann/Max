import XCTest

/// Mac image attachment (task 574): the shared flow seeds a message with
/// an image through the API and opens it in the viewer. Guarded by
/// `MAX_E2E_ATTACHMENTS=1`; see `AttachmentFlow`.
final class MaxMacAttachmentUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSeededImageOpensInViewer() async throws {
        try await AttachmentFlow.run()
    }
}
