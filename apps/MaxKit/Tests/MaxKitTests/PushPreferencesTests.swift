import Foundation
import XCTest
@testable import MaxKit

/// Push switch wire shape and the client's 409 lock (task 334).
final class PushPreferencesTests: XCTestCase {
    func testTheFourSwitchesDecodeWithTheirLock() throws {
        let json = #"{"kinds":[{"kind":"approval","enabled":true,"locked":"approval_waiting"},{"kind":"finished","enabled":false,"locked":null},{"kind":"blocked","enabled":true,"locked":null},{"kind":"question","enabled":true,"locked":null}]}"#
        let answer = try JSONDecoder().decode(PushPreferences.self, from: Data(json.utf8))
        XCTAssertEqual(answer.kinds.map(\.kind), PushPreferenceKind.allCases)
        XCTAssertEqual(answer.kinds.map(\.id), PushPreferenceKind.allCases)
        XCTAssertEqual(answer.kinds.map(\.enabled), [true, false, true, true])
        XCTAssertEqual(answer.kinds[0].locked, .approvalWaiting)
        XCTAssertNil(answer.kinds[1].locked)
        XCTAssertEqual(PushPreferenceKind.allCases.map(\.rawValue), ["approval", "finished", "blocked", "question"])
        XCTAssertEqual(PushLockReason.approvalWaiting.rawValue, "approval_waiting")
    }

    func testA409ApprovalWaitingBecomesTheTypedLock() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PushPreferencesEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!, deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let version = #"{"api_version":3,"engine_version":"0.1.0","chat_queue":false,"features":["push_preferences"]}"#
        let engine = try JSONDecoder().decode(VersionOut.self, from: Data(version.utf8))
        do {
            _ = try await client.setPushPreference(kind: .approval, enabled: false, engine: engine)
            XCTFail("the 409 did not throw")
        } catch let locked as PushPreferenceLocked {
            XCTAssertEqual(locked.kind, .approval)
            XCTAssertEqual(locked.reason, .approvalWaiting)
        }
    }
}

/// A tiny maxd answering every push switch call with the 409 lock.
private final class PushPreferencesEngine: URLProtocol {
    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let body = Data(
            #"{"detail":{"code":"approval_waiting","error":"An approval is waiting.","kind":"approval"}}"#.utf8
        )
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 409, httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
