import XCTest

final class MaxIOSReplyTimingUITests: XCTestCase {
    @MainActor
    func testReplyTimingBaseline() async throws {
        continueAfterFailure = false
        try await ReplyTimingFlow.run()
    }
}
