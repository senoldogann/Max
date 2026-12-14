import Foundation
import XCTest
@testable import MaxKit

/// The journal scope older builds used is part of the update: if its
/// formula drifts, every unsent message is orphaned at the update.
@MainActor
final class PendingChatMigrationTests: XCTestCase {
    private let url = URL(string: "http://127.0.0.1:8770")!

    private func makeClient() -> MaxClient {
        MaxClient(
            baseURL: url, deviceToken: "first-token", session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 10)
        )
    }

    func testTheLegacyScopeIsTheDigestOlderBuildsWrote() async {
        // sha256("max-chat-outbox-v1\0http://127.0.0.1:8770\0first-token"),
        // the scope the build before this one kept the journal under.
        let legacy = await makeClient().legacyPendingChatScope()
        XCTAssertEqual(legacy, "3e4e78b58a7dd7d2f4c7cecb7c0d75639aaf34a01a694bb221212f950b18e46e")
    }

    func testLoadingPostsFindsMessagesWaitingUnderTheLegacyScope() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let client = makeClient()
        let store = ChatCacheStore(directory: root)
        let post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "Sent offline", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: nil, dictated: false
        )
        let legacyScope = await client.legacyPendingChatScope()
        let legacy = store.pendingDirectory.appendingPathComponent(legacyScope, isDirectory: true)
        try PendingChatStore(directory: legacy).save(post)

        let session = ChatSession(
            client: client, speaker: MigrationSilentSpeaker(), cacheStore: store, lastReached: nil
        )
        await session.loadPendingPosts()

        XCTAssertEqual(session.posts, [post])
        XCTAssertFalse(FileManager.default.fileExists(atPath: legacy.path))
    }
}

@MainActor
private final class MigrationSilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
