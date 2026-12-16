import XCTest

/// Mac reply gesture (task 275): the shared flow presses Command-R,
/// clears the chip, starts again from the right-click menu's Reply,
/// sends, and counts the quote inset by accessibility identifier.
final class MaxMacReplyUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testCommandRAndMenuReplyToAMessage() throws {
        try ReplyGestureFlow.run()
    }
}
