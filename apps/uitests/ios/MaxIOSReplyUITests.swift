import XCTest

/// iOS reply gesture (task 275): the shared flow swipes Max's answer
/// right, sends a reply from the chip, and counts the quote inset by
/// accessibility identifier.
final class MaxIOSReplyUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testSwipeRightRepliesToAMessage() throws {
        try ReplyGestureFlow.run()
    }
}
