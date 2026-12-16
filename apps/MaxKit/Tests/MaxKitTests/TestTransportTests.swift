import Foundation
import XCTest
@testable import MaxKit

/// A request started after a test retired its transport fails as an
/// ordinary error instead of raising. The merge queue found this on PR 804:
/// `ChatLiveUpdateTests` invalidated its `URLSession` at teardown, a late
/// request then raised "Task created in a session that has been invalidated",
/// and XCTest reported it against an unrelated test.
@MainActor
final class TestTransportTests: XCTestCase {

    func testARequestAfterRetirementFailsInsteadOfRaising() async {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [UnservedEngine.self]
        let transport = URLSession(configuration: configuration)
        let client = MaxClient(
            baseURL: URL(string: "http://retired-\(UUID().uuidString.lowercased()).test")!,
            deviceToken: "test-token",
            session: transport,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 20)
        )

        retireTestTransport(transport)

        do {
            _ = try await client.conversationChange(id: "c1")
            XCTFail("A retired transport answered a request")
        } catch {
            XCTAssertEqual((error as? URLError)?.code, .cannotConnectToHost)
        }
    }
}

/// A fake engine that serves no host, as `ChangeEngine` does once a test
/// has unregistered its host.
private final class UnservedEngine: URLProtocol {
    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
    }

    override func stopLoading() {}
}
