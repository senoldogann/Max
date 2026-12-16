import Foundation
import Synchronization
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
        let (session, engine) = await makeSession(servesChange: true)
        // The other device posts; its run is queued behind nothing.
        engine.update(token: "t2", messages: queuedElsewhere)

        let followed = expectQueuedRun(on: engine)
        await session.pollChangeOnce()
        await checkFollowedRun(followed)

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from the Mac"])
        XCTAssertEqual(engine.count(suffix: "/v1/runs/r9/events"), 1)
        XCTAssertEqual(session.changeBaseline?.token, "t2")
    }

    func testUnchangedTokenReloadsNothing() async {
        let (session, engine) = await makeSession(servesChange: true)
        let messageReads = engine.count(suffix: "/messages")
        let polls = engine.count(suffix: "/change")

        await session.pollChangeOnce()

        XCTAssertEqual(engine.count(suffix: "/change"), polls + 1)
        XCTAssertEqual(engine.count(suffix: "/messages"), messageReads)
    }

    func testNoPollWhileStreamingThenOneCatchUp() async {
        let (session, engine) = await makeSession(servesChange: true)
        let stream = Task<Void, Never> { try? await Task.sleep(for: .seconds(60)) }
        session.replyTask = stream
        engine.update(token: "t2", messages: queuedElsewhere)
        let polls = engine.count(suffix: "/change")

        await session.pollChangeOnce()

        XCTAssertEqual(engine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)

        // The stream ends: the catch-up sees the queued message and follows it.
        stream.cancel()
        await stream.value
        session.replyTask = nil
        let followed = expectQueuedRun(on: engine)
        await session.catchUpAfterStream(id: "c1")
        await checkFollowedRun(followed)

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from the Mac"])
        XCTAssertEqual(engine.count(suffix: "/v1/runs/r9/events"), 1)
    }

    func testCatchUpKeepsTheStreamedReply() async throws {
        let (session, engine) = await makeSession(servesChange: true)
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
        engine.update(token: "t3", messages: ownReplyStored)

        await session.catchUpAfterStream(id: "c1")

        XCTAssertEqual(session.transcript, onScreen)
        XCTAssertEqual(session.changeBaseline?.token, "t3")
        // The next tick sees the same token: nothing reloads.
        let messageReads = engine.count(suffix: "/messages")
        await session.pollChangeOnce()
        XCTAssertEqual(engine.count(suffix: "/messages"), messageReads)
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

    func testBackgroundPollsNothingAndForegroundCatchesUpOnce() async throws {
        let (session, engine) = await makeSession(servesChange: true)
        session.setForegroundActive(false)
        let messages = """
            [{"id":"cccccccccccccccccccccccccccccccc","conversation_id":"c1","role":"assistant",\
            "text":"while you were away","created_at":"2026-12-11T14:00:00Z"}]
            """
        engine.update(token: "t2", messages: messages)
        let polls = engine.count(suffix: "/change")

        await session.pollChangeOnce()
        XCTAssertEqual(engine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)

        session.setForegroundActive(true)
        let foregroundPoll = try XCTUnwrap(session.changePollTask)
        await foregroundPoll.value

        XCTAssertEqual(engine.count(suffix: "/change"), polls + 1)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["while you were away"])
    }

    func testDeletedChatLeavesThroughTheDeletedElsewherePath() async {
        let (session, engine) = await makeSession(servesChange: true)
        engine.deleteChat()

        await session.pollChangeOnce()

        XCTAssertNil(session.openConversationID)
        XCTAssertFalse(session.isReadOnly)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        let polls = engine.count(suffix: "/change")
        await session.pollChangeOnce()
        XCTAssertEqual(engine.count(suffix: "/change"), polls)
    }

    func testAnEngineWithoutTheRouteIsNeverPolled() async {
        let (session, engine) = await makeSession(servesChange: false)
        engine.deleteChat()

        await session.pollChangeOnce()

        XCTAssertEqual(engine.count(suffix: "/change"), 0)
        XCTAssertEqual(session.openConversationID, "c1")
        XCTAssertNil(session.transcript.failure)
    }

    /// A discarded session never polls: `stopWatching()` discards it, and
    /// the change poll and the stream catch-up both refuse, so a replaced
    /// session sends nothing and shows nothing new.
    func testDiscardedSessionPollsNothing() async {
        let (session, engine) = await makeSession(servesChange: true)
        session.stopWatching()
        engine.update(token: "t2", messages: queuedElsewhere)
        let polls = engine.count(suffix: "/change")

        await session.pollChangeOnce()
        await session.catchUpAfterStream(id: "c1")

        XCTAssertEqual(engine.count(suffix: "/change"), polls)
        XCTAssertTrue(session.transcript.messages.isEmpty)
    }

    /// A second fixture used to reset the first one's pending update (Task 713).
    func testStartingAnotherFixturePreservesTheFirstChange() async {
        let (first, firstEngine) = await makeSession(servesChange: true)
        firstEngine.update(token: "t3", messages: ownReplyStored)
        let (second, _) = await makeSession(servesChange: true)

        await first.pollChangeOnce()
        await second.pollChangeOnce()

        XCTAssertEqual(first.changeBaseline?.token, "t3")
        XCTAssertEqual(first.transcript.messages.map(\.text), ["hi", "hello"])
        XCTAssertEqual(second.changeBaseline?.token, "t1")
        XCTAssertTrue(second.transcript.messages.isEmpty)
    }

    private func expectQueuedRun(on engine: ChangeEngineState) -> XCTestExpectation {
        let followed = expectation(description: "Queued run's event request reached the engine")
        engine.onRunFollow { followed.fulfill() }
        return followed
    }

    private func checkFollowedRun(_ followed: XCTestExpectation) async {
        let timeout = TimeInterval(HeldRequests.hangGuard.components.seconds)
        let result = await XCTWaiter.fulfillment(of: [followed], timeout: timeout)
        XCTAssertEqual(result, .completed)
    }

    private func makeSession(servesChange: Bool) async -> (ChatSession, ChangeEngineState) {
        let host = "change-\(UUID().uuidString.lowercased()).test"
        let engine = ChangeEngineState(servesChange: servesChange)
        ChangeEngine.register(engine, for: host)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ChangeEngine.self]
        let transport = URLSession(configuration: configuration)
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: transport,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(client: client, speaker: SilentSpeaker(), cacheStore: nil, lastReached: nil)
        addTeardownBlock { @MainActor in
            session.stopWatching()
            transport.invalidateAndCancel()
            ChangeEngine.register(nil, for: host)
        }

        // A baseline token is set before its reload finishes. Don't let
        // the automatically started watch overlap the test's first poll.
        session.setForegroundActive(false)
        await session.start()
        if let watch = session.watchTask {
            watch.cancel()
            await watch.value
            session.watchTask = nil
        }
        session.isForegroundActive = true
        await session.pollChangeOnce()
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
        return (session, engine)
    }
}

private let ownerHex = "dddddddddddddddddddddddddddddddd"

private let queuedElsewhere = """
    [{"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"c1","role":"user",\
    "text":"from the Mac","created_at":"2026-12-11T14:00:00Z",\
    "run_id":"r9","run_state":"queued"}]
    """

private let finishedElsewhere = queuedElsewhere.replacingOccurrences(
    of: #""run_state":"queued""#, with: #""run_state":"done""#
)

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

private final class ChangeEngine: URLProtocol {
    private static let engines = Mutex<[String: ChangeEngineState]>([:])

    static func register(_ engine: ChangeEngineState?, for host: String) {
        engines.withLock { $0[host] = engine }
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let host = request.url?.host() ?? ""
        guard let engine = Self.engines.withLock({ $0[host] }) else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        let path = request.url?.path ?? ""
        let (status, body) = engine.answer(path: path)
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": path.hasSuffix("/events") ? "text/event-stream" : "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

/// State belongs to one test client. URLProtocol reads it on its loading
/// thread; the test mutates it on the main actor.
private final class ChangeEngineState: Sendable {
    private struct State {
        var paths: [String] = []
        var token = "t1"
        var messages = "[]"
        var changeStatus = 200
        var followed: (@Sendable () -> Void)?
    }

    private let state = Mutex(State())
    private let servesChange: Bool

    init(servesChange: Bool) {
        self.servesChange = servesChange
    }

    func update(token: String, messages: String) {
        state.withLock {
            $0.token = token
            $0.messages = messages
        }
    }

    func deleteChat() {
        state.withLock { $0.changeStatus = 404 }
    }

    func count(suffix: String) -> Int {
        state.withLock { $0.paths.filter { $0.hasSuffix(suffix) }.count }
    }

    func onRunFollow(_ observer: @escaping @Sendable () -> Void) {
        state.withLock { $0.followed = observer }
    }
    func answer(path: String) -> (Int, String) {
        let (response, followed) = state.withLock { current -> ((Int, String), (@Sendable () -> Void)?) in
            current.paths.append(path)
            if path == "/v1/runs/r9/events" {
                // Real maxd stores the terminal state before it sends Done.
                // Keep the post-Done reload from following a fake queued run again.
                current.messages = finishedElsewhere
                let followed = current.followed
                current.followed = nil
                return ((200, "data: " + #"{"type":"done"}"# + "\n\n"), followed)
            }
            return (responseFor(path: path, state: current), nil)
        }
        followed?()
        return response
    }

    private func responseFor(path: String, state: State) -> (Int, String) {
        switch path {
        case "/v1/version":
            return (
                200,
                #"{"api_version":3,"engine_version":"test","chat_queue":true,"#
                    + #""features":\#(servesChange ? "[\"conversation_change\"]" : "[]")}"#
            )
        case "/v1/conversations":
            // A deleted chat is no longer listed.
            guard state.changeStatus == 200 else { return (200, "[]") }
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
            return (200, state.messages)
        case "/v1/conversations/c1/change":
            return state.changeStatus == 200
                ? (200, "{\"change_token\":\"\(state.token)\"}")
                : (state.changeStatus, #"{"detail":"conversation not found"}"#)
        default:
            return (200, "{}")
        }
    }
}
