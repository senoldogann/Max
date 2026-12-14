import Foundation
import XCTest
@testable import MaxKit

/// Haptics (task 462): the pure event-to-style map, and the approval
/// decision firing exactly one event on success and none on failure.
/// Dictation start/end and reply-finished firing are pinned in
/// `DictationPhaseTests`, which holds the dictation harness.
@MainActor
final class HapticsTests: XCTestCase {

    func testEveryEventHasItsStyle() {
        XCTAssertEqual(hapticStyle(for: .approvalAllowed), .success)
        XCTAssertEqual(hapticStyle(for: .approvalDenied), .warning)
        XCTAssertEqual(hapticStyle(for: .replyFinished), .success)
        XCTAssertEqual(hapticStyle(for: .pushToTalkStarted), .selection)
        XCTAssertEqual(hapticStyle(for: .pushToTalkEnded), .selection)
    }

    func testAllowingAnApprovalPlaysTheAllowedHaptic() async {
        let recorder = RecordingHaptics()
        let session = makeApprovalsSession(recorder: recorder, decisionStatus: 200)
        await session.load()
        await session.decide(id: "a1", allow: true)
        XCTAssertEqual(recorder.events, [.approvalAllowed])
    }

    func testDenyingAnApprovalPlaysTheDeniedHaptic() async {
        let recorder = RecordingHaptics()
        let session = makeApprovalsSession(recorder: recorder, decisionStatus: 200)
        await session.load()
        await session.decide(id: "a1", allow: false)
        XCTAssertEqual(recorder.events, [.approvalDenied])
    }

    func testAFailedDecisionPlaysNoHaptic() async {
        let recorder = RecordingHaptics()
        let session = makeApprovalsSession(recorder: recorder, decisionStatus: 409)
        await session.load()
        await session.decide(id: "a1", allow: true)
        XCTAssertEqual(recorder.events, [])
    }

    /// An approvals session over the stub engine whose decision answers
    /// `decisionStatus`, with a proof flow that never prompts: the stub
    /// engine accepts the first send, so no challenge is ever signed.
    private func makeApprovalsSession(
        recorder: RecordingHaptics, decisionStatus: Int
    ) -> ApprovalsSession {
        ApprovalEngine.decisionStatus = decisionStatus
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ApprovalEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ApprovalsSession(client: client)
        session.haptics = recorder
        session.proofFlow = DeviceProofFlow(
            currentDeviceID: { 7 },
            createChallenge: { PolicyChallenge(
                challengeID: "challenge-1", nonce: "nonce-1",
                expiresAt: "2026-12-11T05:30:00Z") },
            sign: { _, _ in "c2ln" },
            hasLocalKey: { true }
        )
        return session
    }
}

/// Records every haptic played, in order.
@MainActor
final class RecordingHaptics: HapticFeedback {
    private(set) var events: [HapticEvent] = []

    func play(_ event: HapticEvent) {
        events.append(event)
    }
}

/// Serves one pending approval, empty history, and a decision that
/// answers `decisionStatus` with that approval allowed.
private final class ApprovalEngine: URLProtocol {
    nonisolated(unsafe) static var decisionStatus = 200

    override static func canInit(with request: URLRequest) -> Bool { true }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let path = request.url?.path ?? ""
        let query = request.url?.query ?? ""
        let (status, body): (Int, String)
        if path == "/v1/approvals", query.contains("status=pending") {
            status = 200
            body = "[\(Self.approvalJSON)]"
        } else if path == "/v1/approvals" {
            status = 200
            body = "[]"
        } else if path.hasPrefix("/v1/approvals/") {
            status = Self.decisionStatus
            body = Self.approvalJSON
        } else {
            status = 204
            body = ""
        }
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static var approvalJSON: String {
        #"{"id":"a1","run_id":"r1","tool":"browser_act","#
            + #""category":"send","categories":["send"],"summary":"Send","#
            + #""status":"pending","created_at":"2026-12-11T05:00:00Z"}"#
    }
}
