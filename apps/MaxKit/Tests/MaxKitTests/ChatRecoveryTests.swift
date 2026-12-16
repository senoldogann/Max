import Foundation
import XCTest
@testable import MaxKit

final class ChatRecoveryTests: XCTestCase {
    func testFailedAndCompletedRecoveryRowsStayWithTheirOwnerMessage() throws {
        let start = startingRun(with: "Find the hours", at: .now, in: .idle(messages: []))
        let decoder = JSONDecoder()
        let failure = try decoder.decode(
            RunEvent.self,
            from: Data(#"{"type":"recovery_step","id":"a","channel":"web_read","failed":true}"#.utf8)
        )
        let success = RunEvent.recoveryStep(id: "b", channel: "web_search", failed: false)
        let failed = applying(failure, at: .now, to: start)
        let twice = applying(failure, at: .now, to: failed)
        let continued = applying(success, at: .now, to: twice)
        let finished = applying(.done, at: .now, to: continued)
        let goal = try XCTUnwrap(start.messages.first?.id)

        XCTAssertEqual(
            chatTimelineRows(finished).map(\.id),
            [.message(goal), .recoveryStep("\(goal.uuidString):a"), .recoveryStep("\(goal.uuidString):b")]
        )
        XCTAssertEqual(finished.recoverySteps.map(\.failed), [true, false])
        XCTAssertTrue(finished.recoverySteps.allSatisfy { $0.afterMessageID == goal })
        XCTAssertFalse(finished.isRunning)
    }

    func testUnknownRecoveryChannelDoesNotBecomeAVisibleRawToolName() {
        let step = ChatRecoveryStep(
            callID: "a", channel: "unknown_name", failed: true, afterMessageID: UUID()
        )
        let otherUnknown = ChatRecoveryStep(
            callID: "b", channel: "another_unknown", failed: true, afterMessageID: UUID()
        )
        let label = String(localized: step.channelLabel, table: "Chat", bundle: .module)
        XCTAssertEqual(label, String(localized: otherUnknown.channelLabel, table: "Chat", bundle: .module))
        XCTAssertFalse(label.contains("unknown_name"))
        XCTAssertFalse(label.isEmpty)
    }
}
