import XCTest

/// iOS message pictures (task 623): the shared flow seeds a chat
/// carrying a picture and opens it large, by accessibility
/// identifier. Guarded by `MAX_E2E_PICTURES=1`; see
/// `MessagePictureFlow`.
final class MaxIOSPictureUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testMessagePictureOpensLarge() async throws {
        try await MessagePictureFlow.run()
    }
}
