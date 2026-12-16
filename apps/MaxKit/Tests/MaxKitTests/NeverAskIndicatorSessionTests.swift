import Foundation
import XCTest
@testable import MaxKit

/// Task 933 at the session: checking until verified, checking
/// after a failure, stale revisions ignored, shared-store toggles
/// moving the pill at once.
@MainActor
final class NeverAskIndicatorSessionTests: XCTestCase {

    func testIndicatorFollowsReadsFailuresAndTheSharedStore() async {
        let session = makeSession()
        XCTAssertEqual(session.neverAskIndicator, .checking)
        PolicyEngine.answer(status: 200, revision: 5, neverAsk: true)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .on)
        PolicyEngine.answer(status: 500, revision: 5, neverAsk: true)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .checking)
        PolicyEngine.answer(status: 200, revision: 6, neverAsk: false)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .hidden)

        // A stale fetch landing late must not resurrect the mode.
        PolicyEngine.answer(status: 200, revision: 5, neverAsk: true)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .hidden)

        // The Permissions toggle on this device: recorded with its
        // revision, the pill moves without a refetch.
        session.neverAskStore.record(
            PermissionPolicy(revision: 7, categories: [], neverAsk: true),
            client: session.client
        )
        XCTAssertEqual(session.neverAskIndicator, .on)

        // An engine without the mode is known off and never asked.
        let fetches = PolicyEngine.policyFetches
        session.engineInfo = version(features: [])
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .hidden)
        XCTAssertEqual(PolicyEngine.policyFetches, fetches)
    }

    /// Task 943 (dot's static review of #1112): a fresh "on",
    /// then the foreground refresh replaying cached engine info
    /// that says unsupported, then a newly authenticated version
    /// saying the same. The pill stays on through the cached
    /// reading and only the fresh one turns it off.
    func testCachedUnsupportedKeepsFreshOnUntilFreshVersion() async {
        let session = makeSession()
        PolicyEngine.answer(status: 200, revision: 5, neverAsk: true)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .on)

        // Cached unsupported: fetched before the policy evidence.
        session.engineInfo = version(features: [])
        session.engineInfoFetchedAt = Date(timeIntervalSinceNow: -60)
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .on)

        // A newly authenticated engine version, still unsupported.
        session.engineInfo = version(features: [])
        await session.refreshNeverAsk(force: true)
        XCTAssertEqual(session.neverAskIndicator, .hidden)
    }

    private func version(features: [String]) -> VersionOut {
        var info = VersionOut(apiVersion: 3, engineVersion: "test")
        info.features = features
        return info
    }

    private func makeSession() -> ChatSession {
        PolicyEngine.policyFetches = 0
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PolicyEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(
            client: client, speaker: QuietSpeaker(), cacheStore: nil, lastReached: nil
        )
        session.neverAskStore = NeverAskIndicatorStore()
        session.engineInfo = version(features: ["never_ask"])
        return session
    }
}

@MainActor
private final class QuietSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?
    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}

/// Answers only `GET /v1/policy`, as the test last set it.
private final class PolicyEngine: URLProtocol {
    nonisolated(unsafe) static var policyFetches = 0
    nonisolated(unsafe) static var status = 200
    nonisolated(unsafe) static var body = "{}"

    static func answer(status: Int, revision: Int, neverAsk: Bool) {
        self.status = status
        body = #"{"revision":\#(revision),"categories":[],"never_ask":\#(neverAsk)}"#
    }

    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        if request.url?.path == "/v1/policy" { Self.policyFetches += 1 }
        let response = HTTPURLResponse(
            url: request.url!, statusCode: Self.status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(Self.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
