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

    func testNotConnectionErrorForDecodingFailure() {
        XCTAssertFalse(isConnectionError(MaxClientError.decodingFailed(detail: "bad json", codingPath: "", typeName: "")))
    }

    func testNotConnectionErrorForGenericError() {
        struct OtherError: Error {}
        XCTAssertFalse(isConnectionError(OtherError()))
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
