import Foundation
import XCTest
@testable import MaxKit

/// The sorting a refused notification decision gets (task 501): on the
/// Mac it reached only a log line and still counted as decided. The
/// adapter posts exactly what this mapping returns, so a 500 posts a
/// notice and a 409 does not.
final class ApprovalDecisionFailureNoticeTests: XCTestCase {

    func testA500PostsTheOpenMaxNotice() {
        let error = MaxClientError.http(statusCode: 500, body: "engine words")
        XCTAssertEqual(
            approvalDecisionFailureOutcome(for: error), .postNotice(.couldNotSend)
        )
        XCTAssertEqual(approvalDecisionFailureNotice(for: error), .couldNotSend)
    }

    func testA409PostsNoNotice() {
        let error = MaxClientError.http(statusCode: 409, body: "already decided")
        XCTAssertEqual(approvalDecisionFailureOutcome(for: error), .alreadyDecided)
        XCTAssertNil(approvalDecisionFailureNotice(for: error))
    }

    func testA426PostsTheUpdateNoticeNamingTheSide() {
        // The engine is newer than this build: update this app.
        let newer = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"too old","api_version":4}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: newer), .updateNeeded(side: .app)
        )
        // The engine is older than this build: update Max on the Mac.
        let older = MaxClientError.http(
            statusCode: 426,
            body: #"{"detail":{"code":"api_version_mismatch","error":"too new","api_version":2}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: older), .updateNeeded(side: .mac)
        )
        // A body that does not say keeps the app side.
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: MaxClientError.updateNeeded(body: "")),
            .updateNeeded(side: .app)
        )
    }

    func testAConnectionErrorQueuesAndPostsNoNotice() {
        for error in [
            MaxClientError.http(statusCode: 502, body: "<html>Bad Gateway</html>"),
            MaxClientError.tailnetUnreachable,
        ] {
            XCTAssertEqual(
                approvalDecisionFailureOutcome(for: error), .queueForReconnect
            )
            // The shared notice builder still answers couldNotSend,
            // which is what the iPhone posts; the Mac queues instead.
            XCTAssertEqual(approvalDecisionFailureNotice(for: error), .couldNotSend)
        }
        XCTAssertEqual(
            approvalDecisionFailureOutcome(for: URLError(.cannotConnectToHost)),
            .queueForReconnect
        )
    }

    func testADeviceProofFailureOpensThePanelAndPostsNoNotice() {
        XCTAssertEqual(
            approvalDecisionFailureOutcome(for: DeviceProofFailure.cancelled),
            .openApprovalsPanel
        )
        XCTAssertNil(
            approvalDecisionFailureNotice(for: DeviceProofFailure.needsDeviceKey)
        )
        let refusal = MaxClientError.policy(
            PolicyFailure(statusCode: 403, code: "needs_device_proof", message: "proof")
        )
        XCTAssertEqual(
            approvalDecisionFailureOutcome(for: refusal), .openApprovalsPanel
        )
    }

    /// Found by review-468: the approval route answers a proof refusal as
    /// the raw 403, not a typed `.policy`, so it posted the notice instead
    /// of opening the panel.
    func testARaw403ProofRefusalOpensThePanel() {
        for code in ["needs_device_proof", "needs_device_key"] {
            let refusal = MaxClientError.http(
                statusCode: 403, body: #"{"detail":{"code":"\#(code)","error":"proof"}}"#
            )
            XCTAssertEqual(
                approvalDecisionFailureOutcome(for: refusal), .openApprovalsPanel, code
            )
        }
        // The same body with another status is not a proof refusal.
        let notForbidden = MaxClientError.http(
            statusCode: 400, body: #"{"detail":{"code":"needs_device_proof","error":"proof"}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureOutcome(for: notForbidden), .postNotice(.couldNotSend)
        )
    }

    func testAnyOtherRefusalPostsTheOpenMaxNotice() {
        for error in [
            MaxClientError.http(statusCode: 401, body: "no"),
            MaxClientError.http(statusCode: 404, body: "gone"),
            MaxClientError.invalidResponse,
            MaxClientError.decodingFailed(detail: "bad", codingPath: "", typeName: ""),
        ] {
            XCTAssertEqual(
                approvalDecisionFailureNotice(for: error), .couldNotSend,
                "\(error) should post the open-Max notice"
            )
        }
    }

    func testTheNoticeWordsNameTheAnswerAndWhereToGo() {
        let notice = ApprovalDecisionFailureNotice.couldNotSend
        XCTAssertEqual(
            notice.title(locale: .current),
            String(localized: "Your answer didn’t reach Max", table: "Push", bundle: .module)
        )
        XCTAssertEqual(
            notice.body(locale: .current),
            String(
                localized: "Max couldn’t send your answer. Open Max to answer.", table: "Push",
                bundle: .module
            )
        )
        XCTAssertEqual(
            ApprovalDecisionFailureNotice.updateNeeded(side: .app).body(locale: .current),
            updateNeededMessage(side: .app)
        )
        XCTAssertEqual(
            ApprovalDecisionFailureNotice.updateNeeded(side: .mac).body(locale: .current),
            updateNeededMessage(side: .mac)
        )
    }
}
