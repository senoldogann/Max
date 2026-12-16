import Foundation
import XCTest
@testable import MaxKit

/// Ambiguous send recovery (task 728, item 5, from dot's audit): when
/// maxd may have committed a send behind an answer the client cannot
/// read, the composer gets the message back exactly as sent, so the
/// resend repeats the same `reply_to` under the same UUID and the
/// engine answers with the original run instead of starting a second.
@MainActor
final class AmbiguousSendRecoveryTests: DeletedChatTestCase {

    /// The ACK body is undecodable, so the send waits for review with
    /// its reply target back on the chip; sending it again posts the
    /// same UUID, not a fresh one.
    func testAnUndecodableAckRestoresTheReplyTargetAndResendKeepsTheID() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await session.loadPendingPosts()
        session.engineHasQueue = true
        let original = ChatMessage(
            id: UUID(), role: .assistant, text: "The lamp costs €49.",
            date: .now, failure: nil
        )
        let target = messageReplyTarget(for: original, conversationID: "A")
        session.replyTarget = target
        session.setDraft("book that one")
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)
        XCTAssertEqual(post.replyTarget, target)
        XCTAssertNil(session.replyTarget, "the chip left with the send")

        session.setForegroundActive(true)
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            .answer(status: 200, body: "committed, but not JSON")
        await until("the ambiguous send waits for review") {
            session.postTask == nil && session.retryPost?.id == post.id
        }

        XCTAssertEqual(session.draft, "book that one")
        XCTAssertEqual(session.replyTarget, target, "the reply target came back with the text")
        XCTAssertEqual(
            replyToField(target: session.replyTarget, conversationID: "A"), target.reply,
            "the resend carries the same reply_to"
        )

        await session.send(spoken: false, language: "en")
        XCTAssertEqual(session.posts.map(\.id), [post.id], "the resend keeps the message id")
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            .answer(#"{"run_id":"r1","run_state":"done"}"#)
        try await held("GET /v1/conversations/A/messages").answer(messagesJSON("A", text: "from A"))
        await until("the resend was accepted") { session.posts.isEmpty && session.postTask == nil }
    }

    /// A chip set while a targetless send was in flight does not ride
    /// along on its recovery: the restored composer repeats the post,
    /// so its resend still keeps the id.
    func testRecoveryClearsAChipThePostNeverCarried() async throws {
        let (session, _) = try makeSession()
        let (post, put) = try await sendHeld("plain words", from: session)
        let original = ChatMessage(
            id: UUID(), role: .assistant, text: "Something else.",
            date: .now, failure: nil
        )
        session.replyTarget = messageReplyTarget(for: original, conversationID: "A")

        put.answer(status: 500, body: #"{"detail":"boom"}"#)
        await until("the failed send waits for review") {
            session.postTask == nil && session.retryPost?.id == post.id
        }

        XCTAssertEqual(session.draft, "plain words")
        XCTAssertNil(session.replyTarget, "the restored post had no reply target")
    }
}
