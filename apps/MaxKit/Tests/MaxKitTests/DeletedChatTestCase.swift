import Foundation
import XCTest
@testable import MaxKit

/// The helpers the deleted-chat tests share, on top of the held engine of
/// `StaleLoadTestCase`.
@MainActor
class DeletedChatTestCase: StaleLoadTestCase {

    /// maxd's own answer for a conversation it does not have.
    let notFound = #"{"detail":"conversation not found"}"#
    /// The version a current engine with the chat queue answers.
    let versionJSON = #"{"api_version":3,"engine_version":"1.0","chat_queue":true}"#

    /// One reconnect whose reload of A gets this answer.
    func reconnect(_ session: ChatSession, answering status: Int, body: String) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: status, body: body)
        await settle(reload, "the reconnect ended")
    }

    /// A reconnect that finds A gone, and its leaving with no chat left.
    func reconnectFindingAGone(_ session: ChatSession) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        await settle(reload, "the reconnect ended")
    }

    /// Unsent messages of one chat, oldest first, in the session and in its
    /// own journal on disk, where a later session over the same store finds
    /// them. Returns that journal.
    func addUnsentMessages(
        _ texts: [String], to session: ChatSession, in id: String
    ) async throws -> PendingChatStore {
        await session.loadPendingPosts()
        let journal = try XCTUnwrap(session.pendingStore)
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        let posts = try texts.enumerated().map { index, text in
            let post = PendingChatSend(
                id: UUID(), conversationID: id, text: text,
                date: start.addingTimeInterval(TimeInterval(index)),
                spokenLanguage: nil, dictated: false, phase: .review
            )
            try journal.save(post)
            return post
        }
        session.posts += posts
        session.restorePendingBubbles()
        return journal
    }

    /// A second session on the same engine and the same stores, as a root
    /// makes when it replaces one or after the app was killed.
    func makeSuccessor(of session: ChatSession, store: ChatCacheStore) -> ChatSession {
        let successor = ChatSession(client: session.client, speaker: StaleLoadSilentSpeaker(), cacheStore: store)
        successor.setForegroundActive(false)
        addTeardownBlock { @MainActor in successor.stopWatching() }
        return successor
    }

    /// Waits for a task under the hang guard, so a test that fails never
    /// hangs on a request nobody answers.
    func settle(_ task: Task<Void, Never>, _ description: String) async {
        let done = DoneFlag()
        Task { @MainActor in
            await task.value
            done.isDone = true
        }
        await until(description) { done.isDone }
    }

    func assertLive(_ session: ChatSession, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(session.connectionState, .live, file: file, line: line)
        XCTAssertTrue(session.isConnected, file: file, line: line)
        XCTAssertFalse(session.isReadOnly, file: file, line: line)
        XCTAssertNil(session.lastConnectionError, file: file, line: line)
    }
}

/// Whether a watched task ended.
@MainActor
final class DoneFlag {
    var isDone = false
}
