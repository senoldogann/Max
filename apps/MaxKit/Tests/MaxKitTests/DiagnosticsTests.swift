import Foundation
import XCTest
@testable import MaxKit

final class DiagnosticsTests: XCTestCase {

    private let start = Date(timeIntervalSince1970: 1_767_000_000)

    private func screen(_ name: String, after seconds: TimeInterval) -> ReportEvent {
        .screen(at: start.addingTimeInterval(seconds), screen: name)
    }

    func testRingKeepsOnlyTheLastEvents() {
        var ring: [ReportEvent] = []
        for index in 0..<5 {
            ring = appending(screen("chat", after: TimeInterval(index)), to: ring, limit: 3)
        }
        XCTAssertEqual(ring.count, 3)
        XCTAssertEqual(ring.first?.at, start.addingTimeInterval(2))
        XCTAssertEqual(ring.last?.at, start.addingTimeInterval(4))
    }

    func testSuccessfulVersionPollsFoldIntoOneEvent() {
        var ring: [ReportEvent] = [screen("chat", after: 0)]
        for index in 1...4 {
            ring = appending(
                .poll(
                    at: start.addingTimeInterval(TimeInterval(index) * 2),
                    route: "v1/version", status: 200, count: 1
                ),
                to: ring, limit: 200
            )
        }
        XCTAssertEqual(ring.count, 2)
        guard case .poll(let at, let route, let status, let count) = ring[1] else {
            return XCTFail("expected a folded poll event, got \(ring[1])")
        }
        XCTAssertEqual(at, start.addingTimeInterval(2))
        XCTAssertEqual(route, "v1/version")
        XCTAssertEqual(status, 200)
        XCTAssertEqual(count, 4)
    }

    func testPollDoesNotFoldAcrossAnotherEventOrStatus() {
        var ring: [ReportEvent] = [
            .poll(at: start, route: "v1/version", status: 200, count: 3)
        ]
        ring = appending(screen("goals", after: 2), to: ring, limit: 200)
        ring = appending(
            .poll(at: start.addingTimeInterval(4), route: "v1/version", status: 200, count: 1),
            to: ring, limit: 200
        )
        ring = appending(
            .poll(at: start.addingTimeInterval(6), route: "v1/version", status: 500, count: 1),
            to: ring, limit: 200
        )
        XCTAssertEqual(ring.count, 4)
    }

    func testRouteTemplateForEveryMaxClientRoute() {
        let cases: [(String, String)] = [
            ("v1/health", "v1/health"),
            ("v1/version", "v1/version"),
            ("v1/permissions", "v1/permissions"),
            ("v1/conversations", "v1/conversations"),
            ("v1/conversations/abc-123", "v1/conversations/{id}"),
            ("v1/conversations/abc-123/messages", "v1/conversations/{id}/messages"),
            ("v1/approvals", "v1/approvals"),
            ("v1/approvals/abc-123/decision", "v1/approvals/{id}/decision"),
            ("v1/goals", "v1/goals"),
            ("v1/goals/abc-123", "v1/goals/{id}"),
            ("v1/schedules", "v1/schedules"),
            ("v1/schedules/abc-123", "v1/schedules/{id}"),
            ("v1/activity", "v1/activity"),
            ("v1/feed", "v1/feed"),
            ("v1/ideas", "v1/ideas"),
            ("v1/ideas/refresh", "v1/ideas/refresh"),
            ("v1/ideas/abc-123/accept", "v1/ideas/{id}/accept"),
            ("v1/ideas/abc-123/dismiss", "v1/ideas/{id}/dismiss"),
            ("v1/memory/soul", "v1/memory/{file}"),
            ("v1/runs/active", "v1/runs/active"),
            ("v1/runs/stop", "v1/runs/stop"),
            ("v1/runs/abc-123/stop", "v1/runs/{id}/stop"),
            ("v1/runs/abc-123/events", "v1/runs/{id}/events"),
            ("v1/pairing", "v1/pairing"),
            ("v1/pairing/pending", "v1/pairing/pending"),
            ("v1/pairing/pending/abc-123/decision", "v1/pairing/pending/{id}/decision"),
            ("v1/devices", "v1/devices"),
            ("v1/devices/abc-123", "v1/devices/{id}"),
        ]
        for (path, template) in cases {
            XCTAssertEqual(reportRouteTemplate(path: path), template, path)
        }
    }

    func testRouteTemplateNeverKeepsAQuery() {
        XCTAssertEqual(
            reportRouteTemplate(path: "v1/conversations?query=private%20words"),
            "v1/conversations"
        )
    }

    /// A 500 with a body records the status, the route template and the
    /// request id, and none of the body; the request itself carries the
    /// same id in `X-Max-Request-Id`.
    func testServerErrorIsRecordedWithoutTheBody() async {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [FailingEngine.self]
        let diagnostics = DiagnosticsLog(snapshotStore: nil, limit: 200)
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: diagnostics
        )
        do {
            _ = try await client.conversations(query: "private words")
            XCTFail("a 500 must throw")
        } catch {
            // The recorded event is what this test is about.
        }
        let events = await diagnostics.events()
        XCTAssertEqual(events.count, 1)
        guard case .http(_, let method, let route, let status, _, let errorCode, let id)
            = events[0]
        else {
            return XCTFail("expected an http event, got \(events[0])")
        }
        XCTAssertEqual(method, "GET")
        XCTAssertEqual(route, "v1/conversations")
        XCTAssertEqual(status, 500)
        XCTAssertNil(errorCode)
        XCTAssertNotNil(id)
        XCTAssertEqual(FailingEngine.lastRequestID, id?.uuidString.lowercased())
        let encoded = try? JSONEncoder().encode(events)
        XCTAssertFalse(String(decoding: encoded ?? Data(), as: UTF8.self).contains("PRIVATE"))
    }

    func testSnapshotRoundTripInATempDirectory() async throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("diagnostics-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = DiagnosticsSnapshotStore(directory: directory)
        let first = DiagnosticsLog(snapshotStore: store, limit: 200)
        await first.record(screen("chat", after: 0))
        await first.record(
            .connection(at: start, from: .live, to: .lost, reason: "unreachable")
        )
        // The connection transition wrote the snapshot by itself.
        let second = DiagnosticsLog(snapshotStore: store, limit: 200)
        let previous = await second.previousSessionEvents
        XCTAssertEqual(previous.count, 2)
        XCTAssertEqual(previous.first, screen("chat", after: 0))
        await second.record(screen("goals", after: 5))
        await second.writeSnapshot()
        let third = DiagnosticsLog(snapshotStore: store, limit: 200)
        let thirdPrevious = await third.previousSessionEvents
        XCTAssertEqual(thirdPrevious, [screen("goals", after: 5)])
    }

    func testCorruptSnapshotIsDeletedAndStartsEmpty() async throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("diagnostics-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true
        )
        defer { try? FileManager.default.removeItem(at: directory) }
        let file = directory.appendingPathComponent(DiagnosticsSnapshotStore.fileName)
        try Data("not json".utf8).write(to: file)
        let log = DiagnosticsLog(
            snapshotStore: DiagnosticsSnapshotStore(directory: directory), limit: 200
        )
        let previous = await log.previousSessionEvents
        XCTAssertTrue(previous.isEmpty)
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
    }

    /// The one fixture both sides parse: the engine test reads the same
    /// file through `parse_report`, so the shapes cannot drift.
    func testSharedFixtureDecodesAndReencodes() throws {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let fixture = root.appendingPathComponent("engine/tests/fixtures/report-events.json")
        let events = try JSONDecoder().decode(
            [ReportEvent].self, from: Data(contentsOf: fixture)
        )
        XCTAssertEqual(events.count, 6)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let reencoded = try JSONDecoder().decode(
            [ReportEvent].self, from: encoder.encode(events)
        )
        XCTAssertEqual(reencoded, events)
    }

    func testBoundedCutsFieldsToTheEngineLimits() {
        let event = ReportEvent.stream(
            at: start, event: .disconnect, detail: String(repeating: "x", count: 500)
        ).bounded()
        guard case .stream(_, _, let detail) = event else {
            return XCTFail("expected a stream event")
        }
        XCTAssertEqual(detail.count, 200)
        XCTAssertEqual(
            ReportEvent.screen(at: start, screen: "Not A Screen").bounded(),
            .screen(at: start, screen: "unknown")
        )
    }
}

/// Answers every call with a 500 whose body must never reach the trail,
/// remembering the request id the transport sent.
private final class FailingEngine: URLProtocol {
    nonisolated(unsafe) static var lastRequestID: String?

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.lastRequestID = request.value(forHTTPHeaderField: "X-Max-Request-Id")
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: 500,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(#"{"detail":"PRIVATE BODY"}"#.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
