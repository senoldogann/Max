import Foundation
import XCTest
@testable import MaxKit

/// The outbox round trip against a stub engine: the files land first,
/// a 201 deletes the entry, and a 404, a 507 and a 401 each keep it
/// in their state until a later flush delivers it.
final class ReportOutboxTests: XCTestCase {

    /// A fixed moment in the past, so a backing-off entry never
    /// schedules a real retry inside the test run.
    private let now = Date(timeIntervalSince1970: 1_766_000_000)

    override func setUp() {
        super.setUp()
        ReportEngine.statuses = []
        ReportEngine.requests = []
    }

    /// The Mac's Application Support is the user's shared folder: the
    /// outbox stays inside Max's own, apart from maxd's `reports`.
    func testMacOutboxLivesInMaxsOwnFolder() {
        let support = URL(fileURLWithPath: "/Users/owner/Library/Application Support", isDirectory: true)
        XCTAssertEqual(
            ReportOutbox.directory(inApplicationSupport: support).path,
            "/Users/owner/Library/Application Support/Max/ReportOutbox"
        )
    }

    func testSendDeliversAndDeletesTheEntry() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        ReportEngine.statuses = [201]

        let result = try await outbox.send(
            report, client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .delivered)
        let counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
        XCTAssertEqual(ReportEngine.requests.count, 1)
        let request = try XCTUnwrap(ReportEngine.requests.first)
        XCTAssertEqual(request.method, "PUT")
        XCTAssertEqual(
            request.path, "/v1/reports/\(report.id.uuidString.lowercased())"
        )
        let sent = try JSONDecoder().decode(ProblemReport.self, from: request.body)
        XCTAssertEqual(sent, report)
    }

    func testKeptStatesRetryUntilDelivered() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        let client = makeClient()

        ReportEngine.statuses = [404]
        var result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.needsMacUpdate))
        var counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertTrue(
            FileManager.default.fileExists(
                atPath: directory
                    .appendingPathComponent("\(report.id.uuidString.lowercased()).jpg")
                    .path
            )
        )

        ReportEngine.statuses = [507]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        var entries = await outbox.entries()
        XCTAssertEqual(entries.map(\.state), [.storeFull])

        ReportEngine.statuses = [401]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        entries = await outbox.entries()
        XCTAssertEqual(entries.map(\.state), [.waitingForRepair])

        ReportEngine.statuses = [200]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 4)
        result = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.waiting))
    }

    /// A 426 (API version mismatch) keeps the entry like a 404,
    /// shown as an update to make, and the next flush once the
    /// versions match delivers it: never failed forever.
    func testVersionMismatchKeepsEntryUntilVersionsMatch() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        let client = makeClient()
        ReportEngine.statuses = [426]

        let result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.needsMacUpdate))
        var counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))

        // While the versions still differ the flush holds.
        counts = await outbox.flush(
            client: client, versionsMatch: false, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 1)

        ReportEngine.statuses = [201]
        counts = await outbox.flush(
            client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 2)
    }

    func testFailedEntryIsKeptVisibleAndNotResent() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        ReportEngine.statuses = [422]

        let result = try await outbox.send(
            report, client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .queued(.failed(status: 422)))
        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 1))
        XCTAssertEqual(ReportEngine.requests.count, 1)
    }

    func testSendWithoutClientQueuesFilesFirst() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)

        let result = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
        let stem = report.id.uuidString.lowercased()
        for name in ["\(stem).json", "\(stem).jpg", "\(stem).outbox.json"] {
            XCTAssertTrue(
                FileManager.default.fileExists(
                    atPath: directory.appendingPathComponent(name).path
                ),
                name
            )
        }
        let stored = try JSONDecoder().decode(
            ProblemReport.self,
            from: Data(
                contentsOf: directory.appendingPathComponent("\(stem).json")
            )
        )
        XCTAssertNil(stored.screenshotJPEG)
    }

    func testFlushHoldsWhileVersionsDiffer() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        _ = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )

        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: false, now: now
        )

        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    func testServerErrorBacksOffBeforeRetrying() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        let client = makeClient()
        ReportEngine.statuses = [503]

        let result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.waiting))

        ReportEngine.statuses = [201]
        var counts = await outbox.flush(
            client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 1)

        counts = await outbox.flush(
            client: client, versionsMatch: true,
            now: now.addingTimeInterval(31)
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 2)
    }

    /// The sheet opened while Max was unreachable, the connection came
    /// back while the owner typed, and only then was Send tapped: the
    /// report leaves with the client usable at Send, not the missing
    /// one of the moment the sheet opened.
    @MainActor
    func testReportOpenedOfflineIsDeliveredWhenSentAfterTheConnectionReturns() async throws {
        let directory = try makeDirectory()
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: directory))
        let report = try makeReport(screenshot: false)
        ReportEngine.statuses = [201]

        delivery.connectionLost()
        delivery.connectionUsable(client: makeClient())
        let result = try await delivery.send(report, now: now)

        XCTAssertEqual(result, .delivered)
        XCTAssertEqual(ReportEngine.requests.count, 1)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
    }

    /// Once the connection is lost, a send queues instead of trying the
    /// client of the connection that is gone.
    @MainActor
    func testSendAfterTheConnectionIsLostQueues() async throws {
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: try makeDirectory()))
        delivery.connectionUsable(client: makeClient())
        delivery.connectionLost()

        let result = try await delivery.send(try makeReport(screenshot: false), now: now)

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    /// A report written and sent while Max was unreachable waits in the
    /// outbox and leaves with the flush that follows a usable
    /// connection.
    @MainActor
    func testQueuedReportLeavesWithTheFlushAfterTheConnectionReturns() async throws {
        let directory = try makeDirectory()
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: directory))
        let queued = try await delivery.send(try makeReport(screenshot: false), now: now)
        XCTAssertEqual(queued, .queued(.waiting))
        ReportEngine.statuses = [201]

        delivery.connectionUsable(client: makeClient())
        await delivery.flushQueued(now: now)

        XCTAssertEqual(ReportEngine.requests.count, 1)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
    }

    /// The connection became usable and was lost again before the flush
    /// it asked for could start (the iPhone starts that flush in a task
    /// of its own): the flush sends nothing, and a later send queues,
    /// so no report goes to the host the owner just left.
    @MainActor
    func testFlushThatStartsAfterTheConnectionIsLostSendsNothing() async throws {
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: try makeDirectory()))
        _ = try await delivery.send(try makeReport(screenshot: false), now: now)

        delivery.connectionUsable(client: makeClient())
        delivery.connectionLost()
        await delivery.flushQueued(now: now)
        let result = try await delivery.send(try makeReport(screenshot: false), now: now)

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    // MARK: - Helpers

    private func makeDirectory() throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("report-outbox-\(UUID().uuidString)")
        addTeardownBlock {
            try? FileManager.default.removeItem(at: directory)
        }
        return directory
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ReportEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    private func makeReport(screenshot: Bool) throws -> ProblemReport {
        try ProblemReport(
            id: UUID(),
            createdAt: now,
            note: "The chat stopped answering.",
            platform: .ios,
            appVersion: "0.1.0",
            appBuild: "17",
            osVersion: "26.0",
            deviceModel: "iPhone18,2",
            apiVersion: 3,
            connection: .lost,
            screen: "chat",
            conversationID: nil,
            events: [],
            previousSessionEvents: [],
            screenshotJPEG: screenshot
                ? Data([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0xFF, 0xD9]) : nil
        )
    }
}

/// A stub maxd for report intake: answers the queued statuses in
/// order and records every request, body included.
private final class ReportEngine: URLProtocol {
    nonisolated(unsafe) static var statuses: [Int] = []
    nonisolated(unsafe) static var requests: [(method: String, path: String, body: Data)] = []

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.requests.append(
            (request.httpMethod ?? "GET", request.url?.path ?? "", bodyData())
        )
        let status = Self.statuses.isEmpty ? 500 : Self.statuses.removeFirst()
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private func bodyData() -> Data {
        if let body = request.httpBody {
            return body
        }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let read = stream.read(&buffer, maxLength: buffer.count)
            if read <= 0 { break }
            data.append(buffer, count: read)
        }
        return data
    }
}
