import Foundation
import XCTest
@testable import MaxKit

/// A chat session on a held engine, and the helpers the stale-load tests
/// share: each test releases the engine's answers in the order it chooses.
@MainActor
class StaleLoadTestCase: XCTestCase {
    /// The requests this test's engine holds. Set by `makeSession`.
    var requests = HeldRequests()

    func makeSession() throws -> (ChatSession, ChatCacheStore) {
        let engine = HeldEngine.makeEngine()
        requests = engine.requests
        addTeardownBlock { HeldEngine.release(host: engine.host) }
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
        let store = ChatCacheStore(directory: directory)
        let session = ChatSession(
            client: engine.client, speaker: StaleLoadSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        // No watch polls: each test drives the connection signals itself.
        session.setForegroundActive(false)
        addTeardownBlock { @MainActor in session.stopWatching() }
        return (session, store)
    }

    func held(_ key: String) async throws -> HeldRequest {
        let request = await requests.next(key)
        return try XCTUnwrap(request, "\(key) never arrived")
    }

    /// Opens one chat with its answers released at once.
    func open(_ session: ChatSession, _ id: String) async throws {
        let opening = Task { await session.open(conversationID: id) }
        try await answerMode(id)
        try await answerMessages(id)
        await opening.value
    }

    func answerMode(_ id: String) async throws {
        try await held("GET /v1/conversations/\(id)").answer(HeldEngine.conversationJSON(id))
    }

    func answerMessages(_ id: String) async throws {
        try await held("GET /v1/conversations/\(id)/messages").answer(messagesJSON(id, text: "from \(id)"))
    }

    func messagesJSON(_ id: String, text: String) -> String {
        HeldEngine.messagesJSON(
            conversationID: id, text: text, hexID: String(repeating: id.lowercased(), count: 32)
        )
    }

    /// Opens a chat whose owner message has a reply still running, and
    /// returns the held event stream the chat follows for it.
    func openRunning(_ session: ChatSession, _ id: String, runID: String) async throws -> HeldRequest {
        let opening = Task { await session.open(conversationID: id) }
        try await answerMode(id)
        try await held("GET /v1/conversations/\(id)/messages").answer(
            HeldEngine.runningMessagesJSON(
                conversationID: id, text: "from \(id)",
                hexID: String(repeating: id.lowercased(), count: 32), runID: runID
            )
        )
        await opening.value
        let events = try await held("GET /v1/runs/\(runID)/events")
        events.openStream()
        return events
    }

    func loseConnection(_ session: ChatSession) async {
        await session.applyConnectionSignal(
            .unreachable, error: URLError(.notConnectedToInternet), saveCache: false
        )
        XCTAssertEqual(session.connectionState, .lost)
    }

    func assertCache(
        _ store: ChatCacheStore, holds id: String, texts: [String], after session: ChatSession
    ) async throws {
        await session.cacheWrite?.value
        let cached = try XCTUnwrap(try store.load())
        XCTAssertEqual(cached.conversationID, id)
        XCTAssertEqual(cached.messages.map(\.text), texts)
    }

    /// Lets the main actor run until the condition holds, or fails the test
    /// once the hang guard passes. For state that moves because a held
    /// answer was delivered on another thread.
    func until(
        _ description: String, _ condition: @MainActor () -> Bool,
        file: StaticString = #filePath, line: UInt = #line
    ) async {
        let deadline = ContinuousClock.now.advanced(by: HeldRequests.hangGuard)
        while !condition() {
            if ContinuousClock.now > deadline {
                XCTFail("Never reached: \(description)", file: file, line: line)
                return
            }
            await Task.yield()
        }
    }
}

/// Records sentences nowhere: nothing here is spoken.
@MainActor
final class StaleLoadSilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
