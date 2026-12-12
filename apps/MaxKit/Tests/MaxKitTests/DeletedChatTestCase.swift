import Foundation
import XCTest
@testable import MaxKit

/// The helpers the deleted-chat tests share, on top of the held engine of
/// `StaleLoadTestCase`.
@MainActor
class DeletedChatTestCase: StaleLoadTestCase {

    /// maxd's own answer for a conversation it does not have.
    let notFound = #"{"detail":"conversation not found"}"#

    /// One reconnect whose reload of A gets this answer.
    func reconnect(_ session: ChatSession, answering status: Int, body: String) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: status, body: body)
        await reload.value
    }

    /// Unsent messages of one chat, oldest first, in the session and in a
    /// journal of their own, which is returned.
    func addUnsentMessages(
        _ texts: [String], to session: ChatSession, in id: String
    ) throws -> PendingChatStore {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
        let journal = PendingChatStore(directory: directory)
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
        session.pendingStore = journal
        session.posts = posts
        session.restorePendingBubbles()
        return journal
    }

    func assertLive(_ session: ChatSession, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(session.connectionState, .live, file: file, line: line)
        XCTAssertTrue(session.isConnected, file: file, line: line)
        XCTAssertFalse(session.isReadOnly, file: file, line: line)
        XCTAssertNil(session.lastConnectionError, file: file, line: line)
    }
}
