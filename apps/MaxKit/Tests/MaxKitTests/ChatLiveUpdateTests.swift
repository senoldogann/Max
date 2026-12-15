import Foundation
import XCTest
@testable import MaxKit

/// Live updates from the other device (task 134): the watch polls the
/// open chat's change token and reloads on a move, polls nothing while this
/// device streams a reply and catches up once when the stream ends, catches
/// up on return to the foreground, leaves a chat deleted elsewhere, and
/// never polls an engine without the route.
@MainActor
final class ChatLiveUpdateTests: XCTestCase {

    func testTokenChangeReloadsAndFollowsTheQueuedRun() async {
        let session = await makeSession(servesChange: true)
        // The other device posts; its run is queued behind nothing.
        ChangeEngine.token = "t2"
        ChangeEngine.messages = queuedElsewhere

        await session.pollChangeOnce()
        await session.replyTask?.value

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from the Mac"])
        XCTAssertTrue(ChangeEngine.paths.contains("/v1/runs/r9/events"))
        XCTAssertEqual(session.changeBaseline?.token, "t2")
    }

    func testUnchangedTokenReloadsNothing() async {
        let session = await makeSession(servesChange: true)
        let messageReads = ChangeEngine.count(suffix: "/messages")
        let polls = ChangeEngine.count(suffix: "/change")

        await session.pollChangeOnce()

        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls + 1)
        XCTAssertEqual(ChangeEngine.count(suffix: "/messages"), messageReads)
    }

    func testNoPollWhileStreamingThenOneCatchUp() async {
        let session = await makeSession(servesChange: true)
        let stream = Task<Void, Never> { try? await Task.sleep(for: .seconds(60)) }
        session.replyTask = stream
        ChangeEngine.token = "t2"
        ChangeEngine.messages = queuedElsewhere
        let polls = ChangeEngine.count(suffix: "/change")

        await session.pollChangeOnce()

        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)

        // The stream ends: the catch-up sees the queued message and follows it.
        stream.cancel()
        session.replyTask = nil
        await session.catchUpAfterStream(id: "c1")
        await session.replyTask?.value

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from the Mac"])
        XCTAssertTrue(ChangeEngine.paths.contains("/v1/runs/r9/events"))
    }

    func testCatchUpKeepsTheStreamedReply() async throws {
        let session = await makeSession(servesChange: true)
        var owner = ChatMessage(
            id: try uuid(fromHex: ownerHex), role: .owner, text: "hi", date: .now, failure: nil
        )
        owner.runID = "r1"
        let streamed = ChatMessage(
            id: UUID(), role: .assistant, text: "hello", date: .now, failure: nil
        )
        session.transcript = .idle(messages: [owner, streamed])
        session.transcript.completedReplyID = streamed.id
        let onScreen = session.transcript
        ChangeEngine.token = "t3"
        ChangeEngine.messages = ownReplyStored

        await session.catchUpAfterStream(id: "c1")

        XCTAssertEqual(session.transcript, onScreen)
        XCTAssertEqual(session.changeBaseline?.token, "t3")
        // The next tick sees the same token: nothing reloads.
        let messageReads = ChangeEngine.count(suffix: "/messages")
        await session.pollChangeOnce()
        XCTAssertEqual(ChangeEngine.count(suffix: "/messages"), messageReads)
    }

    func testStoredChatAddsToScreen() throws {
        var owner = ChatMessage(
            id: try uuid(fromHex: ownerHex), role: .owner, text: "hi", date: .now, failure: nil
        )
        owner.runID = "r1"
        let streamed = ChatMessage(
            id: UUID(), role: .assistant, text: "hello", date: .now, failure: nil
        )
        var storedReply = ChatMessage(
            id: UUID(), role: .assistant, text: "hello", date: .now, failure: nil
        )
        storedReply.runID = "r1"
        var foreign = ChatMessage(id: UUID(), role: .owner, text: "new", date: .now, failure: nil)
        foreign.runID = "r2"
        let loose = ChatMessage(id: UUID(), role: .assistant, text: "note", date: .now, failure: nil)

        // The streamed reply stands for its stored copy.
        XCTAssertFalse(
            storedChatAddsToScreen(stored: [owner, storedReply], shown: [owner, streamed])
        )
        // A reply the stream never showed is new.
        XCTAssertTrue(storedChatAddsToScreen(stored: [owner, storedReply], shown: [owner]))
        // So is an owner message from the other device.
        XCTAssertTrue(
            storedChatAddsToScreen(
                stored: [owner, storedReply, foreign], shown: [owner, streamed]
            )
        )
        // And a reply with no run, such as one maxd added on its own.
        XCTAssertTrue(storedChatAddsToScreen(stored: [owner, loose], shown: [owner]))
    }

    func testBackgroundPollsNothingAndForegroundCatchesUpOnce() async {
        let session = await makeSession(servesChange: true)
        session.setForegroundActive(false)
        ChangeEngine.token = "t2"
        ChangeEngine.messages = """
            [{"id":"cccccccccccccccccccccccccccccccc","conversation_id":"c1","role":"assistant",\
            "text":"while you were away","created_at":"2026-12-11T14:00:00Z"}]
            """
        let polls = ChangeEngine.count(suffix: "/change")

        await session.pollChangeOnce()
        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)

        session.setForegroundActive(true)
        await session.changePollTask?.value

        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls + 1)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["while you were away"])
    }

    func testDeletedChatLeavesThroughTheDeletedElsewherePath() async {
        let session = await makeSession(servesChange: true)
        ChangeEngine.changeStatus = 404

        await session.pollChangeOnce()

        XCTAssertNil(session.openConversationID)
        XCTAssertFalse(session.isReadOnly)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        let polls = ChangeEngine.count(suffix: "/change")
        await session.pollChangeOnce()
        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls)
    }

    func testAnEngineWithoutTheRouteIsNeverPolled() async {
        let session = await makeSession(servesChange: false)
        ChangeEngine.changeStatus = 404

        await session.pollChangeOnce()

        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), 0)
        XCTAssertEqual(session.openConversationID, "c1")
        XCTAssertNil(session.transcript.failure)
    }

    /// A discarded session never polls: `stopWatching()` discards it, and
    /// the change poll and the stream catch-up both refuse, so a replaced
    /// session sends nothing and shows nothing new.
    func testDiscardedSessionPollsNothing() async {
        let session = await makeSession(servesChange: true)
        session.stopWatching()
        ChangeEngine.token = "t2"
        ChangeEngine.messages = queuedElsewhere
        let polls = ChangeEngine.count(suffix: "/change")

        await session.pollChangeOnce()
        await session.catchUpAfterStream(id: "c1")

        XCTAssertEqual(ChangeEngine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)
    }

    /// A session with chat c1 open. When the engine serves the change route,
    /// the watch's first poll has recorded the baseline; the watch task is
    /// then cancelled and each test drives `pollChangeOnce()` itself.
    /// Cancelling the task, not `stopWatching()`: that discards the
    /// session, and a discarded session follows no queued reply and leaves
    /// no deleted chat, which is what these tests drive.
    private func makeSession(servesChange: Bool) async -> ChatSession {
        ChangeEngine.reset(servesChange: servesChange)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ChangeEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(client: client, speaker: SilentSpeaker(), cacheStore: nil, lastReached: nil)
        await session.start()
        XCTAssertEqual(session.openConversationID, "c1")
        if servesChange {
            // The watch's first tick records the baseline before its reload
            // ends, and `changePollInFlight` stays set until then: both
            // `pollChangeOnce()` and `catchUpAfterStream(id:)` return without
            // doing anything meanwhile. Found on the merge queue (PR 685), where
            // a loaded Mac made the first poll outlast the test's setup. Wait
            // for the whole poll instead of racing it.
            for _ in 0..<500 where session.changeBaseline == nil || session.changePollInFlight {
                try? await Task.sleep(for: .milliseconds(10))
            }
            XCTAssertFalse(session.changePollInFlight)
            XCTAssertEqual(session.changeBaseline, ChangeBaseline(conversationID: "c1", token: "t1"))
        }
        session.watchTask?.cancel()
        session.watchTask = nil
        addTeardownBlock { @MainActor in session.stopWatching() }
        return session
    }
}

private let ownerHex = "dddddddddddddddddddddddddddddddd"

private let queuedElsewhere = """
    [{"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"c1","role":"user",\
    "text":"from the Mac","created_at":"2026-12-11T14:00:00Z",\
    "run_id":"r9","run_state":"queued"}]
    """

private let ownReplyStored = """
    [{"id":"\(ownerHex)","conversation_id":"c1","role":"user",\
    "text":"hi","created_at":"2026-12-11T14:00:00Z","run_id":"r1","run_state":"done"},\
    {"id":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","conversation_id":"c1","role":"assistant",\
    "text":"hello","created_at":"2026-12-11T14:00:01Z","run_id":"r1"}]
    """

/// Records sentences nowhere: nothing here is spoken.
@MainActor
private final class SilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}

/// The smallest maxd with one chat whose change token and messages the
/// test moves, as the other device would.
private final class ChangeEngine: URLProtocol {
    nonisolated(unsafe) static var paths: [String] = []
    nonisolated(unsafe) static var token = "t1"
    nonisolated(unsafe) static var messages = "[]"
    nonisolated(unsafe) static var changeStatus = 200
    nonisolated(unsafe) static var servesChange = true

    static func reset(servesChange: Bool) {
        paths = []
        token = "t1"
        messages = "[]"
        changeStatus = 200
        self.servesChange = servesChange
    }

    static func count(suffix: String) -> Int {
        paths.filter { $0.hasSuffix(suffix) }.count
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let path = request.url?.path ?? ""
        Self.paths.append(path)
        let (status, body) = Self.answer(path: path)
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func answer(path: String) -> (Int, String) {
        switch path {
        case "/v1/version":
            return (
                200,
                #"{"api_version":3,"engine_version":"test","chat_queue":true,"#
                    + #""features":\#(servesChange ? "[\"conversation_change\"]" : "[]")}"#
            )
        case "/v1/conversations":
            // A deleted chat is no longer listed.
            guard changeStatus == 200 else { return (200, "[]") }
            return (
                200,
                """
                [{"id":"c1","title":null,"created_at":"2026-12-11T13:00:00Z",\
                "display_title":"Chat","last_message_at":"2026-12-11T13:00:00Z",\
                "preview":null,"approval_mode":"full_auto","origin":"chat",\
                "title_kind":"literal"}]
                """
            )
        case "/v1/conversations/c1/messages":
            return (200, messages)
        case "/v1/conversations/c1/change":
            return changeStatus == 200
                ? (200, "{\"change_token\":\"\(token)\"}")
                : (changeStatus, #"{"detail":"conversation not found"}"#)
        case "/v1/runs/r9/events":
            return (200, "data: " + #"{"type":"done"}"# + "\n\n")
        default:
            return (200, "{}")
        }
    }

    override func stopLoading() {}
}
