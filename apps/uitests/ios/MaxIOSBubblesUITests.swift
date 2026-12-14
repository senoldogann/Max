import XCTest

/// iOS long-reply bubbles (task 575): the shared flow counts the reply's
/// part bubbles by accessibility identifier. Guarded by
/// `MAX_E2E_BUBBLES=1`; see `ReplyBubblesFlow`.
final class MaxIOSBubblesUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testLongReplyArrivesAsThreeBubbles() throws {
        try ReplyBubblesFlow.run()
    }
}
