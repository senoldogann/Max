import Foundation
import Synchronization
import XCTest
@testable import MaxKit

/// Task 617: the Live Activity token calls' request shape — route, and
/// the `{token, environment}` body the engine stores. The capability
/// gate itself is `GuardedRoutesTests`' to prove.
final class LiveActivityTokenTests: XCTestCase {

    func testTokenCallsSendTheirRouteAndBody() async throws {
        let (client, host) = RecordingEngine.makeClient()
        defer { RecordingEngine.release(host: host) }
        var engine = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        engine.features = [EngineFeature.liveActivity.rawValue]

        try await client.registerLiveActivityStartToken(
            hexToken: "ab12", environment: .sandbox, engine: engine)
        try await client.registerLiveActivityToken(
            runID: "run-1", hexToken: "cd34", environment: .production, engine: engine)
        try await client.clearLiveActivityStartToken(engine: engine)

        let sent = RecordingEngine.requests(host: host)
        XCTAssertEqual(
            sent.map(\.line),
            [
                "PUT /v1/devices/me/live-activity-start-token",
                "PUT /v1/runs/run-1/live-activity-token",
                "DELETE /v1/devices/me/live-activity-start-token",
            ])
        XCTAssertEqual(sent[0].body, ["token": "ab12", "environment": "sandbox"])
        XCTAssertEqual(sent[1].body, ["token": "cd34", "environment": "production"])
        XCTAssertEqual(sent[2].body, [:])
    }
}

/// An engine that records each request's method, path and JSON body and
/// answers 204, as the token routes do. One host per client, so tests
/// that run in parallel never see each other's requests.
private final class RecordingEngine: URLProtocol {
    struct Sent: Sendable {
        var line: String
        var body: [String: String]
    }

    private static let records = Mutex<[String: [Sent]]>([:])

    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let body = request.httpBody ?? Self.read(request.httpBodyStream)
        let fields = body.flatMap {
            try? JSONDecoder().decode([String: String].self, from: $0)
        } ?? [:]
        let sent = Sent(
            line: "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")", body: fields)
        Self.records.withLock { $0[request.url?.host() ?? "", default: []].append(sent) }
        guard let url = request.url,
            let response = HTTPURLResponse(
                url: url, statusCode: 204, httpVersion: "HTTP/1.1", headerFields: nil)
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func read(_ stream: InputStream?) -> Data? {
        guard let stream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(buffer, count: count)
        }
        return data
    }

    static func makeClient() -> (client: MaxClient, host: String) {
        let host = "recording-\(UUID().uuidString.lowercased()).test"
        records.withLock { $0[host] = [] }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [RecordingEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200))
        return (client, host)
    }

    static func requests(host: String) -> [Sent] {
        records.withLock { $0[host] ?? [] }
    }

    static func release(host: String) {
        records.withLock { $0[host] = nil }
    }
}
