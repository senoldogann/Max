import Foundation
import XCTest
@testable import MaxKit

final class ChatTimelineTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 100)

    /// A reply being collected has no row; it pops in whole when the next
    /// non-text event or the end of the run completes its segment.
    func testReplyPopsInWholeWhenItsSegmentCompletes() {
        let started = startingRun(with: "Open the page", at: now, in: .idle(messages: []))
        let owner = ChatTimelineRow.ID.message(started.messages[0].id)

        let collecting = applying(.textDelta("Found "), at: now, to: started)
        let stillCollecting = applying(.textDelta("it."), at: now, to: collecting)
        XCTAssertEqual(chatTimelineRows(stillCollecting).map(\.id), [owner])
        XCTAssertTrue(showsChatTypingIndicator(stillCollecting))

        // Bookkeeping does not complete the segment.
        let usage = applying(.usage(inputTokens: 1, outputTokens: 2), at: now, to: stillCollecting)
        XCTAssertEqual(chatTimelineRows(usage).map(\.id), [owner])

        let reply = ChatTimelineRow.ID.message(stillCollecting.messages[1].id)
        let byTool = applying(
            .toolCall(id: "read", name: "browser_look", argumentsJSON: nil), at: now, to: usage
        )
        XCTAssertEqual(chatTimelineRows(byTool).map(\.id), [owner, reply])
        XCTAssertEqual(byTool.completedReplyID, stillCollecting.messages[1].id)
        XCTAssertEqual(lastVisibleChatMessageID(byTool), stillCollecting.messages[1].id)

        let byDone = applying(.done, at: now, to: stillCollecting)
        XCTAssertEqual(chatTimelineRows(byDone).map(\.id), [owner, reply])
        XCTAssertEqual(byDone.completedReplyID, stillCollecting.messages[1].id)
        XCTAssertFalse(showsChatTypingIndicator(byDone))

        // A segment after a tool call collects, then pops in on its own.
        let next = applying(.textDelta("More."), at: now, to: byTool)
        XCTAssertEqual(chatTimelineRows(next).map(\.id), [owner, reply])
        let finished = applying(.done, at: now, to: next)
        XCTAssertEqual(
            chatTimelineRows(finished).map(\.id),
            [owner, reply, .message(next.messages[2].id)]
        )
        XCTAssertEqual(finished.completedReplyID, next.messages[2].id)
    }

    /// Tool calls leave no row of their own, live or summarized.
    func testToolCallsLeaveNoRow() {
        let started = startingRun(with: "Open the page", at: now, in: .idle(messages: []))
        let reading = applying(
            .toolCall(id: "read", name: "browser_look", argumentsJSON: nil), at: now, to: started
        )
        let running = applying(.textDelta("Found it."), at: now, to: reading)
        let finished = applying(.done, at: now, to: running)

        let messageIDs = finished.messages.map { ChatTimelineRow.ID.message($0.id) }
        XCTAssertEqual(chatTimelineRows(finished).map(\.id), messageIDs)
    }

    func testApprovalCompletesTheSegmentAndStaysByItsMessage() {
        let started = startingRun(with: "Send it", at: now, in: .idle(messages: []))
        let collecting = applying(.textDelta("Sending."), at: now, to: started)
        let waiting = requestingApproval(ApprovalRequestedEvent(id: "one", category: .send, categories: [.send], summary: "Send"), in: collecting)
        let stopped = failingRun(with: "Stopped", in: waiting)

        let owner = ChatTimelineRow.ID.message(started.messages[0].id)
        let reply = ChatTimelineRow.ID.message(collecting.messages[1].id)
        XCTAssertEqual(chatTimelineRows(waiting).map(\.id), [owner, reply, .approval("one")])
        XCTAssertEqual(chatTimelineRows(stopped).map(\.id), [owner, reply, .approval("one")])
        XCTAssertFalse(showsChatTypingIndicator(waiting))
    }
}
