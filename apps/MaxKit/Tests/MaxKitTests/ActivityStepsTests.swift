import Foundation
import XCTest
@testable import MaxKit

final class ActivityStepsTests: XCTestCase {
    func testSnapshotDecodesTypedStepsAndKeepsTheirOrder() throws {
        let wire = """
            {
              "state": "running",
              "truncated": true,
              "steps": [
                {"id": 25, "kind": "browser_navigation", "time": "2026-12-10T09:00:00.123456+00:00"},
                {"id": 26, "kind": "memory_search", "time": "2026-12-10T09:00:00.987654+00:00"},
                {"id": 27, "kind": "approval_requested", "time": "2026-12-10T09:00:01+00:00"}
              ]
            }
            """
        let snapshot = try JSONDecoder().decode(ActivityRunSteps.self, from: Data(wire.utf8))
        XCTAssertEqual(snapshot.state, .unknown("running"))
        XCTAssertTrue(snapshot.truncated)
        XCTAssertEqual(snapshot.steps.map(\.id), [25, 26, 27])
        XCTAssertEqual(snapshot.steps.map(\.kind), [.browserNavigation, .memorySearch, .approvalRequested])
        XCTAssertLessThan(snapshot.steps[0].time, snapshot.steps[1].time)
    }

    @MainActor
    func testOlderEngineKeepsActivityDetailWithoutProbingAgain() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [LegacyStepsEngine.self]
        let client = MaxClient(
            baseURL: try XCTUnwrap(URL(string: "http://maxd.test")),
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ActivitySession(client: client, limit: 10)

        // A missing run returns nil but doesn't turn off steps for other runs.
        let missingRun = try await session.runSteps(id: "deleted")
        XCTAssertNil(missingRun)
        let supportedRun = try await session.runSteps(id: "supported")
        XCTAssertEqual(supportedRun?.state, .finished)
        let legacyEngine = try await session.runSteps(id: "first")
        XCTAssertNil(legacyEngine)
        // The fixture returns 500 for this path: a nil result proves no retry.
        let anotherRow = try await session.runSteps(id: "another")
        XCTAssertNil(anotherRow)
    }

    func testUnknownKindDoesNotMakeOtherStepsUnreadable() throws {
        let wire = """
            {"state":"future_state", "truncated":false, "steps":[
             {"id":1, "kind":"future_kind", "time":"2026-12-10T09:00:00Z"},
             {"id":2, "kind":"memory_edit", "time":"2026-12-10T09:00:01Z"}
            ]}
            """
        let snapshot = try JSONDecoder().decode(ActivityRunSteps.self, from: Data(wire.utf8))
        XCTAssertEqual(snapshot.state, .unknown("future_state"))
        XCTAssertEqual(snapshot.steps.map(\.kind), [.unknown, .memoryEdit])
    }
}

private final class LegacyStepsEngine: URLProtocol {
    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url else { return }
        let (status, body): (Int, String) = switch url.path {
        case "/v1/runs/deleted/steps": (404, #"{"detail":"run not found"}"#)
        case "/v1/runs/supported/steps": (200, #"{"state":"finished","steps":[],"truncated":false}"#)
        case "/v1/runs/first/steps": (404, #"{"detail":"Not Found"}"#)
        default: (500, #"{"detail":"unexpected request"}"#)
        }
        let response = HTTPURLResponse(
            url: url, statusCode: status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
