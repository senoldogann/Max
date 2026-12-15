import Foundation
import XCTest
@testable import MaxKit

/// A list load that began before a local change never overwrites it
/// (task 434, state machine audit findings M15, N-D-2, M59, M60, M63,
/// M64): completing a goal, hiding an idea and pausing a schedule stand
/// when the load that started earlier answers last, a drawer search
/// answer for an older query is dropped, a cancelled search shows no
/// error, and a memory draft typed while a load or save is in flight
/// is kept.
@MainActor
final class ListStaleLoadTests: XCTestCase {

    override func setUp() {
        super.setUp()
        StaleLoadEngine.reset()
    }

    func testACompletedGoalDoesNotComeBackFromAnEarlierLoad() async {
        let session = GoalsSession(client: makeClient())
        await load({ await session.load() }, held: "GET /v1/goals", number: 1)
        XCTAssertEqual(session.goals.map(\.status), [.active])

        let stale = await startLoad({ await session.load() }, held: "GET /v1/goals", number: 2)
        await session.toggle(session.goals[0])
        XCTAssertEqual(session.goals.map(\.status), [.done])

        StaleLoadEngine.answer("GET /v1/goals", number: 2)
        await stale.value
        XCTAssertEqual(session.goals.map(\.status), [.done])
        XCTAssertNil(session.failure)
        XCTAssertFalse(session.isLoading)
    }

    func testAHiddenIdeaDoesNotComeBackFromAnEarlierLoad() async {
        let session = IdeasSession(client: makeClient())
        await load({ await session.load() }, held: "GET /v1/ideas", number: 1)
        XCTAssertEqual(session.ideas.map(\.id), ["i1"])
        XCTAssertTrue(session.hasLoaded)

        let stale = await startLoad({ await session.load() }, held: "GET /v1/ideas", number: 2)
        let dismissed = await session.dismiss(session.ideas[0])
        XCTAssertTrue(dismissed)
        XCTAssertTrue(session.ideas.isEmpty)

        StaleLoadEngine.answer("GET /v1/ideas", number: 2)
        await stale.value
        XCTAssertTrue(session.ideas.isEmpty)
        XCTAssertNil(session.failure)
        XCTAssertFalse(session.isLoading)
    }

    func testAPausedScheduleDoesNotComeBackFromAnEarlierLoad() async {
        let session = SchedulesSession(client: makeClient())
        await load({ await session.load() }, held: "GET /v1/schedules", number: 1)
        XCTAssertEqual(session.schedules.map(\.enabled), [true])

        let stale = await startLoad({ await session.load() }, held: "GET /v1/schedules", number: 2)
        await session.setEnabled(session.schedules[0], enabled: false)
        XCTAssertEqual(session.schedules.map(\.enabled), [false])

        StaleLoadEngine.answer("GET /v1/schedules", number: 2)
        await stale.value
        XCTAssertEqual(session.schedules.map(\.enabled), [false])
        XCTAssertNil(session.failure)
        XCTAssertFalse(session.isLoading)
    }

    /// The drawer search for the older query answers after the newer
    /// one: the newer query's rows stand.
    func testAnOlderDrawerSearchAnswerIsDropped() async {
        let list = SideChatList(client: makeClient())
        let older = await startLoad(
            { await list.load(openConversationID: nil, query: "apple") },
            held: "GET /v1/conversations?query=apple", number: 1
        )
        let newer = await startLoad(
            { await list.load(openConversationID: nil, query: "banana") },
            held: "GET /v1/conversations?query=banana", number: 1
        )
        StaleLoadEngine.answer("GET /v1/conversations?query=banana", number: 1)
        await newer.value
        XCTAssertEqual(list.rows.map(\.id), ["c-banana"])

        StaleLoadEngine.answer("GET /v1/conversations?query=apple", number: 1)
        await older.value
        XCTAssertEqual(list.rows.map(\.id), ["c-banana"])
        XCTAssertNil(list.failure)
    }

    /// A search cancelled because the query changed is not shown as
    /// the Mac not answering.
    func testACancelledDrawerSearchShowsNoError() async {
        let list = SideChatList(client: makeClient())
        let search = await startLoad(
            { await list.load(openConversationID: nil, query: "apple") },
            held: "GET /v1/conversations?query=apple", number: 1
        )
        search.cancel()
        StaleLoadEngine.failCancelled("GET /v1/conversations?query=apple", number: 1)
        await search.value
        XCTAssertNil(list.failure)
    }

    /// Editing begins while a memory load is in flight: the load's
    /// answer does not wipe the draft.
    func testAMemoryDraftBegunDuringALoadIsKept() async {
        let session = MemoryDocumentSession(file: .memory, client: makeClient())
        await load({ await session.load() }, held: "GET /v1/memory/memory", number: 1)
        XCTAssertEqual(session.document?.content, "old")

        StaleLoadEngine.memoryContent = "newer on the server"
        let stale = await startLoad(
            { await session.load() }, held: "GET /v1/memory/memory", number: 2
        )
        session.beginEdit()
        session.draft = "my draft"
        StaleLoadEngine.answer("GET /v1/memory/memory", number: 2)
        await stale.value

        XCTAssertTrue(session.editing)
        XCTAssertEqual(session.draft, "my draft")
        XCTAssertEqual(session.document?.content, "old")
        XCTAssertNil(session.issue)
    }

    /// Typing while a save is in flight: the save lands, and the
    /// newer draft stays open on top of the saved document.
    func testTypingDuringAMemorySaveIsKept() async {
        let session = MemoryDocumentSession(file: .memory, client: makeClient())
        await load({ await session.load() }, held: "GET /v1/memory/memory", number: 1)
        session.beginEdit()
        session.draft = "saved text"

        let save = await startLoad(
            { await session.save() }, held: "PUT /v1/memory/memory", number: 1
        )
        session.draft = "saved text, plus more"
        StaleLoadEngine.answer("PUT /v1/memory/memory", number: 1)
        await save.value

        XCTAssertEqual(session.document?.content, "saved text")
        XCTAssertTrue(session.editing)
        XCTAssertEqual(session.draft, "saved text, plus more")
        XCTAssertNil(session.issue)
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StaleLoadEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    /// Runs one load to its end, answering the held request it makes.
    private func load(
        _ run: @escaping @MainActor () async -> Void, held key: String, number: Int
    ) async {
        let task = await startLoad(run, held: key, number: number)
        StaleLoadEngine.answer(key, number: number)
        await task.value
    }

    /// Starts a load and waits until its `number`th request to `key`
    /// is held by the engine.
    private func startLoad(
        _ run: @escaping @MainActor () async -> Void, held key: String, number: Int
    ) async -> Task<Void, Never> {
        let held = expectation(description: "\(key) request \(number) reached maxd")
        StaleLoadEngine.onHeld = { heldKey, count in
            if heldKey == key && count == number { held.fulfill() }
        }
        let task = Task { await run() }
        await fulfillment(of: [held], timeout: 10)
        return task
    }
}

/// The smallest maxd for these lists. A list read is held with the
/// answer as it was when the request arrived, until the test answers
/// it by its key and number, so a load can answer after a change the
/// same session already made. Mutations answer at once and move the
/// stored answer, like maxd.
private final class StaleLoadEngine: URLProtocol {
    nonisolated(unsafe) static var onHeld: ((String, Int) -> Void)?
    nonisolated(unsafe) static var memoryContent = "old"
    nonisolated(unsafe) private static var goalStatus = "active"
    nonisolated(unsafe) private static var ideaPresent = true
    nonisolated(unsafe) private static var scheduleEnabled = true
    nonisolated(unsafe) private static var held: [(String, StaleLoadEngine, String)] = []
    private static let lock = NSLock()

    static func reset() {
        lock.withLock {
            onHeld = nil
            memoryContent = "old"
            goalStatus = "active"
            ideaPresent = true
            scheduleEnabled = true
            held = []
        }
    }

    /// Answers the `number`th held request to `key` with the body it
    /// saw when it arrived.
    static func answer(_ key: String, number: Int) {
        let (request, body) = lock.withLock { () -> (StaleLoadEngine, String) in
            let matches = held.filter { $0.0 == key }
            return (matches[number - 1].1, matches[number - 1].2)
        }
        request.respond(body)
    }

    /// Fails the `number`th held request to `key` as a cancellation.
    static func failCancelled(_ key: String, number: Int) {
        let request = lock.withLock { held.filter { $0.0 == key }[number - 1].1 }
        request.client?.urlProtocol(request, didFailWithError: URLError(.cancelled))
    }

    override static func canInit(with request: URLRequest) -> Bool { true }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let key = "\(request.httpMethod ?? "GET") \(request.url!.path)"
            + (request.url!.query.map { "?\($0)" } ?? "")
        switch key {
        case "GET /v1/version":
            respond(#"{"api_version":3,"engine_version":"test","features":[]}"#)
        case "PATCH /v1/goals/g1":
            let body = Self.lock.withLock { () -> String in
                Self.goalStatus = "done"
                return Self.goalJSON
            }
            respond(body)
        case "POST /v1/ideas/i1/dismiss":
            Self.lock.withLock { Self.ideaPresent = false }
            respond("", status: 204)
        case "PATCH /v1/schedules/s1":
            let body = Self.lock.withLock { () -> String in
                Self.scheduleEnabled = false
                return Self.scheduleJSON
            }
            respond(body)
        default:
            let (count, onHeld) = Self.lock.withLock { () -> (Int, ((String, Int) -> Void)?) in
                Self.held.append((key, self, Self.body(for: key)))
                return (Self.held.filter { $0.0 == key }.count, Self.onHeld)
            }
            onHeld?(key, count)
        }
    }

    override func stopLoading() {}

    /// The answer a held request carries: the stored state as it is
    /// when the request arrives.
    private static func body(for key: String) -> String {
        switch key {
        case "GET /v1/goals":
            return "[" + goalJSON + "]"
        case "GET /v1/ideas":
            return ideaPresent ? "[" + ideaJSON + "]" : "[]"
        case "GET /v1/schedules":
            return "[" + scheduleJSON + "]"
        case "GET /v1/conversations?query=apple":
            return "[" + conversationJSON(id: "c-apple", title: "apple pie") + "]"
        case "GET /v1/conversations?query=banana":
            return "[" + conversationJSON(id: "c-banana", title: "banana bread") + "]"
        case "GET /v1/memory/memory":
            return memoryJSON(content: memoryContent, sha: "sha-old")
        case "PUT /v1/memory/memory":
            return memoryJSON(content: "saved text", sha: "sha-new")
        default:
            return "{}"
        }
    }

    private static var goalJSON: String {
        """
        {"id":"g1","title":"Ship it","category":"Work","status":"\(goalStatus)",\
        "progress_note":"","created_at":"2026-12-14T10:00:00Z"}
        """
    }

    private static let ideaJSON = """
        {"id":"i1","title":"Sort the receipts","why":"It is growing.","kind":"chat",\
        "prompt":"Sort them","cron":null,"created_at":"2026-12-14T10:00:00Z"}
        """

    private static var scheduleJSON: String {
        """
        {"id":"s1","goal_id":null,"prompt":"Check the inbox","kind":"cron",\
        "cron":"0 9 * * 1-5","run_at":null,"timezone":"Europe/Helsinki",\
        "needs_desktop":false,"approval_mode":"ask_risky",\
        "provider":"claude-subscription","enabled":\(scheduleEnabled),\
        "last_slot":null,"created_at":"2026-12-14T10:00:00Z"}
        """
    }

    private static func conversationJSON(id: String, title: String) -> String {
        """
        {"id":"\(id)","title":"\(title)","created_at":"2026-12-14T10:00:00Z",\
        "display_title":"\(title)","last_message_at":"2026-12-14T10:00:00Z",\
        "approval_mode":"ask_risky","origin":"chat","title_kind":"literal"}
        """
    }

    private static func memoryJSON(content: String, sha: String) -> String {
        """
        {"file":"memory","content":"\(content)","sha256":"\(sha)",\
        "bytes":\(content.utf8.count),"budget_bytes":65536,\
        "updated_at":"2026-12-14T10:00:00Z"}
        """
    }

    private func respond(_ body: String, status: Int = 200) {
        let response = HTTPURLResponse(
            url: request.url!, statusCode: status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        if !body.isEmpty {
            client?.urlProtocol(self, didLoad: Data(body.utf8))
        }
        client?.urlProtocolDidFinishLoading(self)
    }
}
