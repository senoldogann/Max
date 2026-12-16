import Foundation
import XCTest
@testable import MaxKit

final class ChatTimelineTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 100)

    /// While work runs, its provisional text has no row. Only the
    /// answer is shown at completion.
    func testOnlyTheFinalCandidatePopsInAtCompletion() {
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
        XCTAssertEqual(chatTimelineRows(byTool).map(\.id), [owner])
        XCTAssertNil(byTool.completedReplyID)

        let byDone = applying(.done, at: now, to: stillCollecting)
        XCTAssertEqual(chatTimelineRows(byDone).map(\.id), [owner, reply])
        XCTAssertEqual(byDone.completedReplyID, stillCollecting.messages[1].id)
        XCTAssertFalse(showsChatTypingIndicator(byDone))

        // Only the candidate after the tool call can pop in.
        let next = applying(.textDelta("More."), at: now, to: byTool)
        XCTAssertEqual(chatTimelineRows(next).map(\.id), [owner])
        let finished = applying(.done, at: now, to: next)
        XCTAssertEqual(
            chatTimelineRows(finished).map(\.id),
            [owner, .message(next.messages[1].id)]
        )
        XCTAssertEqual(finished.completedReplyID, next.messages[1].id)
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

    func testApprovalStaysVisibleWithoutPublishingTheCandidate() {
        let started = startingRun(with: "Send it", at: now, in: .idle(messages: []))
        let collecting = applying(.textDelta("Sending."), at: now, to: started)
        let waiting = requestingApproval(ApprovalRequestedEvent(id: "one", category: .send, categories: [.send], summary: "Send"), in: collecting)
        let stopped = failingRun(with: "Stopped", in: waiting)

        let owner = ChatTimelineRow.ID.message(started.messages[0].id)
        let reply = ChatTimelineRow.ID.message(collecting.messages[1].id)
        XCTAssertEqual(chatTimelineRows(waiting).map(\.id), [owner, .approval("one")])
        XCTAssertEqual(chatTimelineRows(stopped).map(\.id), [owner, .approval("one"), reply])
        XCTAssertFalse(showsChatTypingIndicator(waiting))
    }

    /// Task 718: an allowed approval folds away, so the chat list
    /// has no row for it; a denied or expired one stays as its one
    /// muted line, and a pending one keeps its card.
    func testDecidedApprovalsFoldAwayFromTheChatList() {
        let started = startingRun(with: "Run it", at: now, in: .idle(messages: []))
        let waiting = requestingApproval(
            ApprovalRequestedEvent(id: "one", category: .runCommands, categories: [.runCommands], summary: "Run"),
            in: started
        )
        let owner = ChatTimelineRow.ID.message(started.messages[0].id)
        XCTAssertEqual(chatTimelineRows(waiting).map(\.id), [owner, .approval("one")])

        let allowed = resolvingApproval(id: "one", status: .allowed, in: waiting)
        XCTAssertEqual(chatTimelineRows(allowed).map(\.id), [owner])
        XCTAssertFalse(showsChatEmptyState(allowed))

        let denied = resolvingApproval(id: "one", status: .denied, in: waiting)
        XCTAssertEqual(chatTimelineRows(denied).map(\.id), [owner, .approval("one")])

        let expired = resolvingApproval(id: "one", status: .expired, in: waiting)
        XCTAssertEqual(chatTimelineRows(expired).map(\.id), [owner, .approval("one")])
    }
}
