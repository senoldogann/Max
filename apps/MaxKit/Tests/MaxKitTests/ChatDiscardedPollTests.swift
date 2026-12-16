import Foundation
import XCTest
@testable import MaxKit

/// A discarded session sends nothing more, even when a request it sent
/// before the discard is answered afterwards. Found on the merge queue
/// (PR 799): a test teardown discarded a session and invalidated its
/// transport while a change poll was between its token and its reload, and
/// the reload then created a task on the invalidated URL session
/// (NSGenericException in `ChatLiveUpdateTests`).
@MainActor
final class ChatDiscardedPollTests: DeletedChatTestCase {

    func testPollDiscardedWhileTheTokenIsInFlightAsksForNoMessages() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineServesChangeToken = true
        session.isForegroundActive = true

        let poll = Task { await session.pollChangeOnce() }
        let change = try await held("GET /v1/conversations/A/change")
        session.stopWatching()
        change.answer(#"{"change_token":"t2"}"#)
        await settle(poll, "the change poll ended")

        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"))
    }

    func testCatchUpDiscardedWhileTheTokenIsInFlightAsksForNoMessages() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineServesChangeToken = true

        let catchUp = Task { await session.catchUpAfterStream(id: "A") }
        let change = try await held("GET /v1/conversations/A/change")
        session.stopWatching()
        change.answer(#"{"change_token":"t2"}"#)
        await settle(catchUp, "the catch-up ended")

        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"))
    }
}
