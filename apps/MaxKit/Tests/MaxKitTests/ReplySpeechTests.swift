import Foundation
import XCTest
@testable import MaxKit

/// A spoken send reads the reply aloud sentence by sentence; a composer send,
/// dictated or typed, is silent (task 880), and a failed run stops the speech.
/// The engine is a stubbed URLSession, the speaker records instead of speaking.
@MainActor
final class ReplySpeechTests: XCTestCase {

    func testSpokenSendEnqueuesSentencesInOrder() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"I found it. It leaves at nine. It costs"}"#,
            #"{"type":"text_delta","text":" little"}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        session.setDraft("find a flight")
        await session.send(spoken: true, language: "en-US")
        await finishSend(session)

        XCTAssertEqual(
            speaker.sentences.map(\.text),
            ["I found it.", "It leaves at nine.", "It costs little"]
        )
        XCTAssertEqual(Set(speaker.sentences.map(\.language)), ["en-US"])
    }

    /// Task 798: the retry drops the candidate's unfinished sentence
    /// without stopping accepted narration already handed to playback.
    func testRetryDropsTheUnspokenSuffixAndReadsTheReplacement() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"One hundred twenty. And another"}"#,
            #"{"type":"text_delta","text":"\n\nCount: 12.","starts_turn":true}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        session.setDraft("Count them.")
        await session.send(spoken: true, language: "en-US")
        await finishSend(session)

        XCTAssertEqual(speaker.stopCount, 1)
        XCTAssertEqual(speaker.sentences.map(\.text), ["One hundred twenty.", "Count: 12."])
    }

    func testMarkedTextAfterAToolDoesNotCancelEarlierSpeech() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"Checking."}"#,
            #"{"type":"tool_call","id":"c1","name":"browser_look"}"#,
            #"{"type":"text_delta","text":"\n\nFound it.","starts_turn":true}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        session.setDraft("Find one.")
        await session.send(spoken: true, language: "en-US")
        await finishSend(session)

        XCTAssertEqual(speaker.stopCount, 1)
        XCTAssertEqual(speaker.sentences.map(\.text), ["Checking.", "Found it."])
    }

    /// Task 787: Stop speaking silences the rest of the reply that is
    /// streaming, not only what was queued; the next run speaks again.
    func testStopSpeakingSilencesTheRestOfTheRunOnly() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [])
        defer { session.stopWatching() }
        session.speakingRunID = "r1"
        session.speak(
            .textDelta("One. Two", startsTurn: false), language: "en-US", runID: "r1")

        session.stopSpeaking()
        session.speak(
            .textDelta(" three. Four.", startsTurn: false), language: "en-US", runID: "r1")
        session.speak(.done, language: "en-US", runID: "r1")

        XCTAssertEqual(speaker.sentences.map(\.text), ["One."])

        session.speakingRunID = "r2"
        session.speak(
            .textDelta("Next run.", startsTurn: false), language: "en-US", runID: "r2")
        session.speak(.done, language: "en-US", runID: "r2")

        XCTAssertEqual(speaker.sentences.map(\.text), ["One.", "Next run."])
    }

    func testTypedSendStaysSilent() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"Merhaba. Uçuş hazır."}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        var feedback: [ChatHaptic] = []
        session.haptic = { feedback.append($0) }
        session.setDraft("uçuş bul")
        await session.send(spoken: false, language: "tr-TR")
        await finishSend(session)

        XCTAssertTrue(speaker.sentences.isEmpty)
        XCTAssertEqual(speaker.stopCount, 0)
        XCTAssertEqual(feedback, [.replyFinished])
    }

    /// Task 880, reported by the owner: a message sent by dictation had its
    /// reply read aloud. A dictated composer send posts no spoken language,
    /// waiting offline or not, and the speaker hears nothing.
    func testDictatedComposerSendStaysSilent() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"Uçuş hazır. Saat dokuzda."}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        session.restoreDraft("uçuş bul", dictated: true)
        StubEngine.failRequests = true
        defer { StubEngine.failRequests = false }
        await session.sendFromComposer(language: "tr-TR")
        await finishSend(session)

        XCTAssertEqual(session.posts.map(\.text), ["uçuş bul"])
        XCTAssertEqual(session.posts.first?.dictated, true)
        XCTAssertNil(session.posts.first?.spokenLanguage)

        StubEngine.failRequests = false
        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        await finishSend(session)
        for _ in 0..<1000 where session.transcript.messages.last?.text != "Uçuş hazır. Saat dokuzda." {
            await Task.yield()
        }

        XCTAssertEqual(session.transcript.messages.last?.text, "Uçuş hazır. Saat dokuzda.")
        XCTAssertTrue(speaker.sentences.isEmpty)
        XCTAssertEqual(speaker.stopCount, 0)
    }

    func testErrorStopsSpeechAndDropsTheTail() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"Bakıyorum. Bir saniye"}"#,
            #"{"type":"error","code":"quota","message":"window used up"}"#,
        ])
        defer { session.stopWatching() }
        session.setDraft("bak")
        await session.send(spoken: true, language: "tr-TR")
        await finishSend(session)

        XCTAssertEqual(speaker.sentences.map(\.text), ["Bakıyorum."])
        XCTAssertEqual(speaker.stopCount, 2)
    }

    /// Reading a finished reply aloud speaks its spoken text sentence by
    /// sentence, stopping whatever was speaking first.
    func testReadAloudSpeaksAFinishedReply() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [])
        defer { session.stopWatching() }
        let stopsBefore = speaker.stopCount

        session.readAloud(
            ChatMessage(
                id: UUID(), role: .assistant,
                text: "**Found it.** It leaves at nine. See `messages`.",
                date: .now, failure: nil
            ),
            language: "en-US"
        )

        XCTAssertEqual(speaker.stopCount, stopsBefore + 1)
        XCTAssertEqual(speaker.sentences.map(\.text), ["Found it.", "It leaves at nine.", "See messages."])
        XCTAssertEqual(Set(speaker.sentences.map(\.language)), ["en-US"])
    }

    /// A send that never reaches maxd keeps the message on screen and in the
    /// queue, waiting for the connection, and marks the chat lost. The
    /// composer stays empty: the same PUT repeats once maxd is back.
    func testSendToLostEngineKeepsTheMessageQueuedAndMarksTheChatLost() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [])
        defer { session.stopWatching() }
        session.setDraft("find a flight")
        StubEngine.failRequests = true
        defer { StubEngine.failRequests = false }
        await session.send(spoken: false, language: "en-US")
        await finishSend(session)

        XCTAssertEqual(session.draft, "")
        XCTAssertTrue(session.isReadOnly)
        XCTAssertFalse(session.isConnected)
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertEqual(session.transcript.messages.last?.text, "find a flight")
        XCTAssertEqual(session.posts.map(\.text), ["find a flight"])
        XCTAssertFalse(session.transcript.messages.contains { $0.needsSendReview })
        XCTAssertFalse(session.transcript.isRunning)
    }

    /// A new chat while maxd is gone stays offline: the composer stays
    /// disabled and nothing claims a connection the app does not have.
    func testNewChatWhileLostStaysOffline() async {
        let session = await makeSession(speaker: FakeSpeaker(), events: [])
        defer { session.stopWatching() }
        session.setDraft("find a flight")
        StubEngine.failRequests = true
        defer { StubEngine.failRequests = false }
        await session.send(spoken: false, language: "en-US")
        await finishSend(session)
        XCTAssertEqual(session.connectionState, .lost)

        session.startNewConversation()

        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertNil(session.openConversationID)
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertTrue(session.isReadOnly)
        XCTAssertFalse(session.isConnected)
        XCTAssertNotNil(session.lastConnectionError)
    }

    /// A spoken send that cannot reach maxd waits in the queue with its
    /// spoken language, and the reply is still read aloud in that language
    /// when the message finally posts (task 580).
    func testOfflineSpokenSendKeepsItsLanguageWhenItFinallyPosts() async {
        let speaker = FakeSpeaker()
        let session = await makeSession(speaker: speaker, events: [
            #"{"type":"text_delta","text":"Uçuş hazır."}"#,
            #"{"type":"done"}"#,
        ])
        defer { session.stopWatching() }
        session.setDraft("uçuş bul")
        StubEngine.failRequests = true
        defer { StubEngine.failRequests = false }
        await session.send(spoken: true, language: "tr-TR")
        await finishSend(session)

        XCTAssertEqual(session.posts.first?.spokenLanguage, "tr-TR")
        XCTAssertTrue(speaker.sentences.isEmpty)

        StubEngine.failRequests = false
        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        await finishSend(session)
        for _ in 0..<1000 where speaker.sentences.isEmpty {
            await Task.yield()
        }

        XCTAssertEqual(speaker.sentences.map(\.text), ["Uçuş hazır."])
        XCTAssertEqual(Set(speaker.sentences.map(\.language)), ["tr-TR"])
    }

    /// The queued entry's spoken language survives the journal, so a
    /// spoken message written offline still speaks after a relaunch.
    func testQueuedSpokenLanguageSurvivesTheJournal() throws {
        let post = PendingChatSend(
            id: UUID(), conversationID: "c1", text: "uçuş bul", date: .now,
            spokenLanguage: "tr-TR", dictated: true)
        let decoded = try JSONDecoder().decode(
            PendingChatSend.self, from: JSONEncoder().encode(post))
        XCTAssertEqual(decoded.spokenLanguage, "tr-TR")
        XCTAssertTrue(decoded.dictated)
    }

    private func finishSend(_ session: ChatSession) async {
        await session.postTask?.value
        await session.replyTask?.value
    }

    /// A session connected to the stub engine, ready to send.
    private func makeSession(speaker: FakeSpeaker, events: [String]) async -> ChatSession {
        StubEngine.events = events
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(client: client, speaker: speaker, cacheStore: nil, lastReached: nil)
        await session.start()
        XCTAssertTrue(session.isConnected)
        return session
    }
}

/// Records the sentences instead of speaking them. Stops are counted from the
/// send itself: a spoken send stops once before it starts, so an error makes
/// two.
@MainActor
private final class FakeSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?
    private(set) var sentences: [(text: String, language: String)] = []
    private(set) var stopCount = 0

    func enqueue(_ sentence: String, language: String) {
        sentences.append((sentence, language))
    }

    func stop() {
        stopCount += 1
    }
}

/// The smallest maxd that lets a chat session connect and stream one run.
/// `failRequests` drops every request with a connection error, as a
/// stopped maxd would.
private final class StubEngine: URLProtocol {
    nonisolated(unsafe) static var events: [String] = []
    nonisolated(unsafe) static var failRequests = false

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        if Self.failRequests {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        let path = request.url?.path ?? ""
        let body: String
        switch (request.httpMethod ?? "GET", path) {
        case ("GET", "/v1/health"):
            body = #"{"status":"ok"}"#
        case ("GET", "/v1/version"):
            body = #"{"api_version":\#(ClientVersion.current.apiVersion),"engine_version":"test","chat_queue":true}"#
        case ("GET", "/v1/conversations"):
            body = #"[{"id":"c1","title":"Chat","created_at":"2026-12-10T04:00:00Z","origin":"chat","title_kind":"literal"}]"#
        case ("GET", "/v1/conversations/c1/messages"):
            body = "[]"
        case ("PUT", let path) where path.hasPrefix("/v1/conversations/c1/messages/"):
            body = #"{"run_id":"r1","run_state":"running"}"#
        case ("GET", "/v1/runs/r1/events"):
            body = Self.events.map { "data: \($0)\n\n" }.joined()
        default:
            body = "{}"
        }
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: 200,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
