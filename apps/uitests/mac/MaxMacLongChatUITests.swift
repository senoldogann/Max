import XCTest

/// Mac long-chat send (task 881): after a send in a chat of 110
/// messages, the reply is on screen. Guarded by `MAX_E2E_LONG_CHAT=1`;
/// see `LongChatSendFlow`.
final class MaxMacLongChatUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testReplyStaysInViewAfterSendInLongChat() async throws {
        try await LongChatSendFlow.run()
    }
}
