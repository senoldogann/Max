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
    let versionJSON: String =
        #"{"api_version":\#(ClientVersion.current.apiVersion),"engine_version":"1.0","chat_queue":true}"#

    /// One reconnect whose reload of A gets this answer.
    func reconnect(_ session: ChatSession, answering status: Int, body: String) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: status, body: body)
        await settle(reload, "the reconnect ended")
    }

    /// A reconnect that finds A gone, for a session that holds unsent text:
    /// it leaves for a new chat without listing the chats.
    func reconnectFindingAGone(_ session: ChatSession) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        await settle(reload, "the reconnect ended")
    }

    /// A reconnect that finds A gone, for a session with no unsent text:
    /// it lists the chats to open the newest, and none is left.
    func reconnectFindingAGoneListingNoChat(_ session: ChatSession) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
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
        let successor = ChatSession(
            client: session.client, speaker: StaleLoadSilentSpeaker(), cacheStore: store,
            lastReached: nil
        )
        successor.setForegroundActive(false)
        addTeardownBlock { @MainActor in successor.stopWatching() }
        return successor
    }

    /// The order of calls of `performReconnect(trigger:)` in
    /// apps/ios/IOSRootView+Connection.swift: the handover, the old
    /// session's discard, a new session prepared from the handover and
    /// made foreground-active, as `connectAndStart()` does from the scene
    /// phase, its start, whose requests `answer` releases, then the same
    /// handover's finish.
    ///
    /// Assumes the scene has already reported an active phase.
    ///
    /// Not modelled: the root returns before `finish` when the token check
    /// rejects the new token (`resolveReconnectCandidate`), when
    /// `IOSConnection.connect()` ends `.unpaired` or `.unavailable`, so no
    /// new session is made, and when the start ends unavailable (an HTTP
    /// error, a rejected token or another API version in
    /// `connectAndStart()`); this helper always finishes.
    func replaceAsIOS(
        _ session: ChatSession, store: ChatCacheStore,
        answering answer: (ChatSession) async throws -> Void
    ) async throws -> ChatSession {
        let handover = session.handover()
        session.stopWatching()
        let successor = makeSuccessor(of: session, store: store)
        successor.prepare(replacing: handover)
        let foreground = ChatSceneForeground()
        foreground.sceneChanged(isActive: true)
        let starting = Task { _ = await foreground.start(successor) }
        try await answer(successor)
        await settle(starting, "the replacement started")
        successor.finish(replacing: handover)
        return successor
    }

    /// The Mac's calls with a pause the Mac never makes: a first handover
    /// prepares the new session, its start runs while the old session keeps
    /// working (`meanwhile` releases the start's requests and does what
    /// happens during the connect), then, after the test awaited the end of
    /// the start, a second handover, the old session's discard and the
    /// finish. The pause lets the start's post task run before `finish`, a
    /// state the Mac cannot reach (review round 6, finding 2); the tests on
    /// it check that such a state is still handled. The Mac's own order is
    /// `connectAsMac(_:store:)`.
    func replaceWithAPauseBeforeFinish(
        _ session: ChatSession, store: ChatCacheStore,
        meanwhile: (ChatSession) async throws -> Void
    ) async throws -> ChatSession {
        let successor = makeSuccessor(of: session, store: store)
        successor.setForegroundActive(true)
        successor.prepare(replacing: session.handover())
        let starting = Task { _ = await successor.start() }
        try await meanwhile(successor)
        await settle(starting, "the replacement started")
        let handover = session.handover()
        session.stopWatching()
        successor.finish(replacing: handover)
        return successor
    }

    /// The order of calls of `connect()` in apps/mac/MacRootView.swift,
    /// lines 218-247, with `MacConnection.connect(handover:)`, lines 56-64 of
    /// apps/mac/MacConnection.swift: a first handover prepares the new
    /// session and its start runs while the old session stays on screen and
    /// keeps working; then, with no suspension after the start returns, a
    /// second handover, the old session's discard and the finish with that
    /// second handover. The new session is foreground-active from the
    /// start, as a Mac session always is. Returns the new session at once
    /// and the task that runs the connect: the test releases the start's
    /// requests and acts on the old session while the start is held, then
    /// waits for the task.
    ///
    /// Not modelled: `MacConnection.connect` returns no session, so no
    /// `finish`, when the start fails without a connection error or the
    /// engine needs an update; `connect()` discards the new session and
    /// keeps the old one when its task was cancelled; and the side chats'
    /// reload after the finish.
    func connectAsMac(_ session: ChatSession, store: ChatCacheStore) -> (ChatSession, Task<Void, Never>) {
        let successor = makeSuccessor(of: session, store: store)
        successor.setForegroundActive(true)
        let connecting = Task {
            successor.prepare(replacing: session.handover())
            _ = await successor.start()
            let handover = session.handover()
            session.stopWatching()
            successor.finish(replacing: handover)
        }
        return (successor, connecting)
    }

    /// Answers a start that opens A, the newest and only chat: the
    /// version, the chat list and A's messages.
    func answerStartOpeningA() async throws {
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("A"))]")
        try await answerMessages("A")
    }

    /// Answers a start that opens the chat the replaced session had open:
    /// the version, that chat's messages and the chat itself. Such a start
    /// never lists the chats (task 379, item 1).
    func answerStartOpeningCarried(_ id: String) async throws {
        try await held("GET /v1/version").answer(versionJSON)
        try await answerCarriedChat(id)
    }

    /// Answers the two requests a carried start makes for its chat when
    /// something else already answers every version check.
    func answerCarriedChat(_ id: String) async throws {
        try await answerMessages(id)
        try await answerMode(id)
    }

    /// Opens A and sends one message whose post maxd holds.
    func sendHeld(_ text: String, from session: ChatSession) async throws -> (PendingChatSend, HeldRequest) {
        try await open(session, "A")
        await session.loadPendingPosts()
        session.engineHasQueue = true
        session.setDraft(text)
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)
        session.setForegroundActive(true)
        let put = try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
        return (post, put)
    }

    /// Answers every version check from now on, whichever session makes
    /// it: a watch poll of a session in the foreground can come at any time.
    func answerEveryVersionCheck() {
        let requests = self.requests
        let json = versionJSON
        let answering = Task {
            while let check = await requests.next("GET /v1/version") {
                check.answer(json)
            }
        }
        addTeardownBlock { answering.cancel() }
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
