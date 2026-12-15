import XCTest

final class MaxMacReplyTimingUITests: XCTestCase {
    @MainActor
    func testReplyTimingBaseline() async throws {
        continueAfterFailure = false
        try await ReplyTimingFlow.run()
    }
}
