import Foundation
import XCTest
@testable import MaxKit

final class MaxClientErrorTests: XCTestCase {

    func testConnectionErrorForRefusedConnection() {
        XCTAssertTrue(isConnectionError(URLError(.cannotConnectToHost)))
    }

    func testConnectionErrorForLostConnection() {
        XCTAssertTrue(isConnectionError(URLError(.networkConnectionLost)))
    }

    func testConnectionErrorForNoInternet() {
        XCTAssertTrue(isConnectionError(URLError(.notConnectedToInternet)))
    }

    func testNotConnectionErrorForHTTPFailure() {
        XCTAssertFalse(isConnectionError(MaxClientError.http(statusCode: 500, body: "boom")))
    }

    /// Tailscale serve answers 502 or 504 itself while maxd is down, so the
    /// phone must treat those as a lost connection and go offline.
    func testConnectionErrorForProxyAnswers() {
        XCTAssertTrue(isConnectionError(MaxClientError.http(statusCode: 502, body: "")))
        XCTAssertTrue(isConnectionError(MaxClientError.http(statusCode: 504, body: "")))
        XCTAssertFalse(isConnectionError(MaxClientError.http(statusCode: 503, body: "")))
        XCTAssertFalse(isConnectionError(MaxClientError.http(statusCode: 401, body: "")))
    }

    func testNotConnectionErrorForDecodingFailure() {
        XCTAssertFalse(isConnectionError(MaxClientError.decodingFailed(detail: "bad json", codingPath: "", typeName: "")))
    }

    func testNotConnectionErrorForGenericError() {
        struct OtherError: Error {}
        XCTAssertFalse(isConnectionError(OtherError()))
    }

    private func makeClient(protocolClass: URLProtocol.Type) -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [protocolClass]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    /// A protected request carries the API version header; version
    /// discovery does not, so the gate can always read the engine's
    /// version and name the side to update.
    func testVersionHeaderOnProtectedRequestsOnly() async throws {
        VersionHeaderEngine.reset()
        let client = makeClient(protocolClass: VersionHeaderEngine.self)

        _ = try await client.serverInfo()
        XCTAssertNil(VersionHeaderEngine.apiHeader(forPath: "/v1/version"))

        _ = try await client.conversations(query: nil)
        XCTAssertEqual(
            VersionHeaderEngine.apiHeader(forPath: "/v1/conversations"),
            ClientVersion.current.apiHeaderValue
        )
    }

    /// A 426 answer is the typed update-needed error, not a plain HTTP
    /// failure a caller might retry.
    func testUpgradeRequiredMapsToUpdateNeeded() async {
        let client = makeClient(protocolClass: UpgradeRequiredEngine.self)
        do {
            _ = try await client.conversations(query: nil)
            XCTFail("a 426 answer must throw")
        } catch let error as MaxClientError {
            guard case .updateNeeded(let body) = error else {
                return XCTFail("expected updateNeeded, got \(error)")
            }
            XCTAssertTrue(body.contains("API version"))
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
    }

    /// A response whose third conversation has a number where
    /// `title_kind` should be a string fails with the coding path of
    /// that field, not only the decoder's message.
    func testDecodingFailureCarriesCodingPathAndType() async {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [WrongFieldTypeEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        do {
            _ = try await client.conversations(query: nil)
            XCTFail("a number title_kind must not decode")
        } catch let error as MaxClientError {
            guard case .decodingFailed(_, let codingPath, let typeName) = error else {
                return XCTFail("expected decodingFailed, got \(error)")
            }
            XCTAssertEqual(codingPath, "[2].title_kind")
            XCTAssertEqual(typeName, "String")
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
    }
}

/// Answers the conversation list with a wrong field type in the third
/// item: `title_kind` is a number, not a string.
private final class WrongFieldTypeEngine: URLProtocol {
    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let item = { (id: String, kind: String) in
            "{\"id\":\"\(id)\",\"created_at\":\"2026-12-10T04:00:00Z\","
                + "\"origin\":\"chat\",\"title_kind\":\(kind)}"
        }
        let body = "["
            + item("c1", "\"literal\"") + ","
            + item("c2", "\"literal\"") + ","
            + item("c3", "3") + "]"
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

/// Records the API version header of each request by path, answering the
/// version route and an empty conversation list.
private final class VersionHeaderEngine: URLProtocol {
    nonisolated(unsafe) private static var headersByPath: [String: String?] = [:]

    static func reset() {
        headersByPath = [:]
    }

    static func apiHeader(forPath path: String) -> String? {
        headersByPath[path] ?? nil
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let path = request.url?.path ?? ""
        Self.headersByPath[path] = request.value(forHTTPHeaderField: "X-Max-API")
        let body = path == "/v1/version"
            ? #"{"api_version":3,"engine_version":"test"}"#
            : "[]"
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

/// Refuses every request with 426, as an engine on a newer API version
/// refuses a build that speaks an older one.
private final class UpgradeRequiredEngine: URLProtocol {
    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: 426,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(
            self,
            didLoad: Data(#"{"detail":"this app speaks an old API version"}"#.utf8)
        )
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
