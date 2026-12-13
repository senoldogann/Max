import Foundation
import XCTest
@testable import MaxKit

/// Where the transcript scrolls as it changes: always to the last visible
/// item, so a bubble that pops in above the live browser card keeps the
/// card in view.
final class ChatScrollTargetTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 100)

    func testCardStaysTheTargetWhenAMessagePopsInAboveIt() {
        let collecting = applying(.textDelta("Found the page."), at: now, to: browsingRun())
        let popped = applying(
            .toolCall(id: "look", name: "browser_look", argumentsJSON: nil), at: now, to: collecting
        )
        let reply = ChatTimelineRow.ID.message(collecting.messages[1].id)

        XCTAssertEqual(chatTimelineRows(popped).last?.id, reply)
        XCTAssertEqual(chatScrollTarget(popped), .liveBrowserCard)
        let old = chatScrollTail(collecting)
        let new = chatScrollTail(popped)
        XCTAssertNotEqual(old, new)
        XCTAssertTrue(chatScrollFollowsTail(from: old, to: new, atBottom: true, ownerScrolling: false))
        XCTAssertFalse(chatScrollAnimatesTail(from: old, to: new))
    }

    func testDotsAreTheTargetWhileMaxWorks() {
        let idle = ChatTranscript.idle(messages: [])
        let started = startingRun(with: "Hi", at: now, in: idle)
        let collecting = applying(.textDelta("Hel"), at: now, to: started)

        XCTAssertEqual(chatScrollTarget(started), .typingIndicator)
        XCTAssertTrue(chatScrollAnimatesTail(from: chatScrollTail(idle), to: chatScrollTail(started)))
        // A reply token still being collected moves nothing at the bottom.
        XCTAssertEqual(chatScrollTail(collecting), chatScrollTail(started))
    }

    func testCardStaysTheTargetWhileAnApprovalWaits() {
        let collecting = applying(.textDelta("Sending."), at: now, to: browsingRun())
        let waiting = requestingApproval(sendApproval, in: collecting)

        XCTAssertEqual(chatTimelineRows(waiting).last?.id, .approval("one"))
        XCTAssertEqual(chatScrollTarget(waiting), .liveBrowserCard)
        XCTAssertTrue(
            chatScrollFollowsTail(from: chatScrollTail(collecting), to: chatScrollTail(waiting), atBottom: true, ownerScrolling: false)
        )
    }

    func testWithoutTheCardTheTargetIsTheLastRow() {
        let started = startingRun(with: "Send it", at: now, in: .idle(messages: []))
        let collecting = applying(.textDelta("Sending."), at: now, to: started)
        let waiting = requestingApproval(sendApproval, in: collecting)
        XCTAssertEqual(chatScrollTarget(waiting), .approval("one"))

        let finished = applying(.done, at: now, to: collecting)
        XCTAssertEqual(chatScrollTarget(finished), .message(collecting.messages[1].id))
        XCTAssertNil(chatScrollTarget(.idle(messages: [])))
    }

    func testReplyIsTheTargetWhenTheCardGoesAwayAfterTheRun() {
        let collecting = applying(.textDelta("Here it is."), at: now, to: browsingRun())
        let finished = applying(.done, at: now, to: collecting)

        XCTAssertFalse(showsLiveBrowserCard(finished))
        XCTAssertEqual(chatScrollTarget(finished), .message(collecting.messages[1].id))
        let old = chatScrollTail(collecting)
        let new = chatScrollTail(finished)
        XCTAssertTrue(chatScrollFollowsTail(from: old, to: new, atBottom: true, ownerScrolling: false))
        XCTAssertFalse(chatScrollAnimatesTail(from: old, to: new))
    }

    func testAFailureSitsBelowTheLastRow() {
        let failed = failingRun(with: "Stopped", in: browsingRun())
        XCTAssertEqual(chatScrollTarget(failed), .runFailure)
    }

    /// Max's additions leave an owner reading further up where they are;
    /// the owner's own send always brings them to the bottom.
    func testOnlyTheOwnersSendPullsAnOwnerReadingAbove() {
        let idle = ChatTranscript.idle(messages: [])
        let started = startingRun(with: "Open the page", at: now, in: idle)
        let browsing = applying(
            .toolCall(id: "go", name: "browser_navigate", argumentsJSON: nil), at: now, to: started
        )

        XCTAssertTrue(chatScrollFollowsTail(from: chatScrollTail(idle), to: chatScrollTail(started), atBottom: false, ownerScrolling: false))
        XCTAssertFalse(
            chatScrollFollowsTail(from: chatScrollTail(started), to: chatScrollTail(browsing), atBottom: false, ownerScrolling: false)
        )
    }

    /// An approval holds the run until the owner answers it, so it comes
    /// into view even for an owner reading further up; the same approval
    /// arriving again does not pull them back down.
    func testANewApprovalPullsAnOwnerReadingAbove() {
        let started = startingRun(with: "Send it", at: now, in: .idle(messages: []))
        let collecting = applying(.textDelta("Sending."), at: now, to: started)
        let waiting = requestingApproval(sendApproval, in: collecting)

        XCTAssertTrue(
            chatScrollFollowsTail(from: chatScrollTail(collecting), to: chatScrollTail(waiting), atBottom: false, ownerScrolling: false)
        )
        XCTAssertFalse(
            chatScrollFollowsTail(from: chatScrollTail(waiting), to: chatScrollTail(waiting), atBottom: false, ownerScrolling: false)
        )
    }

    private var sendApproval: ApprovalRequestedEvent {
        ApprovalRequestedEvent(id: "one", category: .send, categories: [.send], summary: "Send")
    }

    private func browsingRun() -> ChatTranscript {
        let started = startingRun(with: "Open the page", at: now, in: .idle(messages: []))
        return applying(
            .toolCall(id: "go", name: "browser_navigate", argumentsJSON: #"{"url": "https://example.com"}"#),
            at: now, to: started
        )
    }
}
