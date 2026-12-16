import Foundation
import XCTest
@testable import MaxKit

/// Races at the edges of a reply (task 429, state machine audit task 409):
/// the first conversation created twice, a half-collected reply cached as
/// finished, and the Done refetch dropping what arrived while it ran.
@MainActor
final class ChatSessionRaceTests: StaleLoadTestCase {

    private func frame(_ id: Int, _ json: String) -> String {
        HeldEngine.eventFrame(id: id, json: json)
    }

    /// A send racing an approval-mode change in a new chat creates one
    /// conversation, and both the message and the mode land in it (M3).
    func testASendRacingAnApprovalToggleCreatesOneConversation() async throws {
        let (session, _) = try makeSession()
        session.setDraft("hi")

        let sending = Task { await session.send(spoken: false, language: "en-US") }
        let toggling = Task { await session.setApprovalMode(.askRisky) }
        let create = try await held("POST /v1/conversations")
        create.answer(HeldEngine.conversationJSON("c-new"))

        await until("the send queued or a second conversation was created") {
            session.transcript.messages.contains { $0.text == "hi" }
                || self.requests.hasArrived("POST /v1/conversations")
        }
        let secondCreate = requests.hasArrived("POST /v1/conversations")
        XCTAssertFalse(secondCreate, "the race created a second conversation")
        if secondCreate {
            // Let the losing caller finish so the test can end.
            try await held("POST /v1/conversations").answer(HeldEngine.conversationJSON("c-new"))
        }
        try await held("PATCH /v1/conversations/c-new").answer(
            HeldEngine.conversationJSON("c-new")
                .replacingOccurrences(of: "full_auto", with: "ask_risky")
        )
        await sending.value
        await toggling.value

        XCTAssertEqual(session.openConversationID, "c-new")
        XCTAssertEqual(session.approvalMode, .askRisky)
        XCTAssertNil(session.approvalModeError)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["hi"])
        XCTAssertEqual(session.posts.map(\.conversationID), ["c-new"])
    }

    /// The connection drops while a reply segment is still being
    /// collected: the cache keeps the owner's message and not the
    /// half-collected reply, which stays hidden on screen (N-A1-1).
    func testAHalfCollectedReplyIsNotCachedWhenTheConnectionDrops() async throws {
        let (session, store) = try makeSession()
        let events = try await openRunning(session, "A", runID: "run-a")
        events.send(frame(1, #"{"type":"text_delta","text":"half reply"}"#))
        await until("the reply segment is being collected") {
            session.transcript.collectingReplyID != nil
                && session.transcript.messages.last?.text == "half reply"
        }

        await session.applyConnectionSignal(
            .unreachable, error: URLError(.notConnectedToInternet), saveCache: true
        )

        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertNotNil(session.transcript.collectingReplyID)
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    /// A message maxd accepts while the Done refetch is in flight, and
    /// the approval asked during the reply, both survive the stored
    /// messages replacing the streamed copy (N-A2-1, N-A2-2). The
    /// approval was allowed, so its card folds away (task 718) and
    /// only its state remains.
    func testTheDoneRefetchKeepsAnAcceptedMessageAndTheApprovalCard() async throws {
        let (session, _) = try makeSession()
        session.engineHasQueue = true
        let events = try await openRunning(session, "A", runID: "run-a")
        events.send(frame(1, #"{"type":"text_delta","text":"Checking. "}"#))
        events.send(
            frame(
                2,
                #"{"type":"approval_requested","approval_id":"a1","category":"system_settings","summary":"Change a setting"}"#
            )
        )
        events.send(
            frame(3, #"{"type":"approval_resolved","approval_id":"a1","status":"allowed"}"#)
        )
        events.send(frame(4, #"{"type":"text_delta","text":"Done checking."}"#))
        events.send(frame(5, #"{"type":"done"}"#))
        events.finish()

        // The refetch is in flight; the owner sends the next message and
        // maxd accepts it before the stored list comes back.
        let refetch = try await held("GET /v1/conversations/A/messages")
        session.setForegroundActive(true)
        session.setDraft("and this")
        await session.send(spoken: false, language: "en-US")
        let post = try XCTUnwrap(session.posts.first)
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)").answer(
            #"{"run_id":"run-b","run_state":"queued"}"#
        )
        await until("the second message was accepted") {
            session.transcript.messages.last?.runID == "run-b"
        }

        refetch.answer(
            #"""
            [{"id":"\#(String(repeating: "a", count: 32))","conversation_id":"A","role":"user",\#
            "text":"from A","created_at":"2026-12-11T01:00:00Z","run_id":"run-a","run_state":"done"},\#
            {"id":"\#(String(repeating: "b", count: 32))","conversation_id":"A","role":"assistant",\#
            "text":"stored reply","created_at":"2026-12-11T01:00:05Z","run_id":"run-a"}]
            """#
        )
        await until("the stored reply replaced the streamed one") {
            session.transcript.messages.contains { $0.text == "stored reply" }
        }

        XCTAssertEqual(
            session.transcript.messages.map(\.text), ["from A", "stored reply", "and this"]
        )
        XCTAssertEqual(session.transcript.messages.last?.runID, "run-b")
        XCTAssertEqual(session.transcript.messages.last?.runState, .queued)
        let ownerID = try uuid(fromHex: String(repeating: "a", count: 32))
        let replyID = try uuid(fromHex: String(repeating: "b", count: 32))
        // The allowed card folds away (task 718); the approval
        // itself survives the refetch, as the status check below
        // shows.
        XCTAssertEqual(
            chatTimelineRows(session.transcript).map(\.id),
            [.message(ownerID), .message(replyID), .message(post.id)]
        )
        XCTAssertEqual(session.transcript.approvals.first?.status, .allowed)
    }

    /// The merge itself: a queued message accepted during the fetch is
    /// kept, one still pending is left for its bubble restore, and cards
    /// anchored under the streamed segment move under the stored reply.
    func testMergingRefetchedMessagesKeepsAcceptedAndReanchorsCards() {
        let owner = UUID(uuidString: "00000000-0000-0000-0000-000000000001")!
        let segment = UUID(uuidString: "00000000-0000-0000-0000-000000000002")!
        let stillPending = UUID(uuidString: "00000000-0000-0000-0000-000000000003")!
        let accepted = UUID(uuidString: "00000000-0000-0000-0000-000000000004")!
        let storedReply = UUID(uuidString: "00000000-0000-0000-0000-000000000005")!
        let date = Date(timeIntervalSince1970: 1_000)
        var transcript = ChatTranscript.idle(messages: [
            ChatMessage(id: owner, role: .owner, text: "hi", date: date, failure: nil),
            ChatMessage(id: segment, role: .assistant, text: "Checking.", date: date, failure: nil),
            ChatMessage(id: stillPending, role: .owner, text: "later", date: date, failure: nil),
            ChatMessage(id: accepted, role: .owner, text: "now", date: date, failure: nil),
        ])
        transcript.approvals = [
            ChatApproval(
                id: "a1", category: .systemSettings, categories: [.systemSettings],
                summary: "Change a setting", status: .allowed, afterMessageID: segment,
                isDeciding: false, decisionError: nil
            )
        ]
        transcript.secretRequests = [
            ChatSecretRequest(
                id: "s1", label: "Token", reason: "Sign in", site: "example.com",
                kind: .apiKey, status: .saved, afterMessageID: segment,
                isDeciding: false, decisionError: nil
            )
        ]
        let stored = [
            ChatMessage(id: owner, role: .owner, text: "hi", date: date, failure: nil),
            ChatMessage(
                id: storedReply, role: .assistant, text: "stored reply", date: date, failure: nil
            ),
        ]

        let merged = mergingRefetchedMessages(
            stored, into: transcript,
            shownBeforeFetch: [owner, segment, stillPending, accepted],
            pendingBeforeFetch: [stillPending, accepted],
            pendingNow: [stillPending]
        )

        XCTAssertEqual(merged.messages.map(\.id), [owner, storedReply, accepted])
        XCTAssertEqual(merged.approvals.first?.afterMessageID, storedReply)
        XCTAssertEqual(merged.secretRequests.first?.afterMessageID, storedReply)
    }
}
