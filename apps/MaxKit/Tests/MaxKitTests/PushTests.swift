import Foundation
import XCTest
@testable import MaxKit

/// The pure push parts: token hex encoding and the environment mapping.
/// No APNs, network or notification center.
final class PushTests: XCTestCase {

    // MARK: - Hex token

    func testHexTokenEncoding() {
        XCTAssertEqual(hexPushToken(Data([0x00, 0x0f, 0x10, 0xff, 0xab])), "000f10ffab")
        XCTAssertEqual(hexPushToken(Data([0xde, 0xad, 0xbe, 0xef])), "deadbeef")
    }

    func testHexTokenEncodingOfEmptyToken() {
        XCTAssertEqual(hexPushToken(Data()), "")
    }

    // MARK: - Environment

    func testEnvironmentMapping() {
        XCTAssertEqual(pushEnvironment(isDebugBuild: true), .sandbox)
        XCTAssertEqual(pushEnvironment(isDebugBuild: false), .production)
        XCTAssertEqual(PushEnvironment.sandbox.rawValue, "sandbox")
        XCTAssertEqual(PushEnvironment.production.rawValue, "production")
    }
}

extension PushTests {

    // MARK: - Payload decoding

    func testDecodesApprovalPayload() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL", "alert": ["title": "Max", "body": "Pay?"]],
            "kind": "approval",
            "approval_id": "appr_123",
            "summary": "Pay the invoice",
        ]
        XCTAssertEqual(
            pushKind(userInfo: payload),
            .approval(id: "appr_123", summary: "Pay the invoice")
        )
    }

    func testRejectsApprovalCategoryWithoutKind() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "approval_id": "appr_9",
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testRejectsNumericApprovalID() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "kind": "approval",
            "approval_id": 42,
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testDecodesRunFinishedAndBlocked() {
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_finished"]), .runFinished)
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_blocked"]), .runBlocked)
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_failed"]), .runFailed)
        XCTAssertEqual(pushKind(userInfo: ["kind": "schedule_disabled"]), .scheduleDisabled)
    }

    func testRejectsUnknownAndMalformedPayloads() {
        XCTAssertNil(pushKind(userInfo: [:]))
        XCTAssertNil(pushKind(userInfo: ["kind": "something_else"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": ""]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": true]))
        XCTAssertNil(pushKind(userInfo: ["aps": ["category": "OTHER"]]))
    }

    func testDecodesLocalFailedAnswerNotices() {
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_failed", "approval_id": "appr_1",
            ]),
            .approvalDecisionFailed(id: "appr_1")
        )
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_update_needed",
                "approval_id": "appr_1", "update_side": "app",
            ]),
            .approvalDecisionUpdateNeeded(id: "appr_1", side: .app)
        )
        XCTAssertEqual(
            pushKind(userInfo: [
                "kind": "approval_decision_update_needed",
                "approval_id": "appr_1", "update_side": "mac",
            ]),
            .approvalDecisionUpdateNeeded(id: "appr_1", side: .mac)
        )
        XCTAssertNil(pushKind(userInfo: ["kind": "approval_decision_failed"]))
        XCTAssertNil(pushKind(userInfo: [
            "kind": "approval_decision_update_needed", "approval_id": "appr_1",
        ]))
        XCTAssertNil(pushKind(userInfo: [
            "kind": "approval_decision_update_needed",
            "approval_id": "appr_1", "update_side": "phone",
        ]))
    }
}

extension PushTests {

    // MARK: - Failed notification answers

    /// An answer from a notification that a 426 refuses earns a
    /// notice, so the owner sees it while the run waits. The notice
    /// names the side the 426 body names, in the update sentence the
    /// screens show.
    func testA426AnswerEarnsAnUpdateNoticeNamingTheSide() {
        let newEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":4}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: newEngine), .updateNeeded(side: .app)
        )
        let oldEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":2}}"#
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(for: oldEngine), .updateNeeded(side: .mac)
        )
        XCTAssertEqual(
            approvalDecisionFailureNotice(
                for: MaxClientError.http(statusCode: 426, body: "")
            ),
            .updateNeeded(side: .app)
        )
        let notice = ApprovalDecisionFailureNotice.updateNeeded(side: .mac)
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "en_US")),
            updateNeededMessage(side: .mac, locale: Locale(identifier: "en_US"))
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "tr")),
            updateNeededMessage(side: .mac, locale: Locale(identifier: "tr"))
        )
    }

    /// Every other failure reaches the owner too, never only a log
    /// line: the notice says the answer could not be sent and to open
    /// Max, in English and Turkish.
    func testOtherFailuresEarnACouldNotSendNotice() {
        let failures: [Error] = [
            URLError(.notConnectedToInternet),
            MaxClientError.http(statusCode: 401, body: "{}"),
            MaxClientError.http(statusCode: 500, body: "boom"),
            MaxClientError.invalidResponse,
            MaxClientError.tailnetUnreachable,
        ]
        for failure in failures {
            XCTAssertEqual(
                approvalDecisionFailureNotice(for: failure), .couldNotSend,
                "\(failure)"
            )
        }
        let notice = ApprovalDecisionFailureNotice.couldNotSend
        XCTAssertEqual(
            notice.title(locale: Locale(identifier: "en_US")),
            "Your answer didn’t reach Max"
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "en_US")),
            "Max couldn’t send your answer. Open Max to answer."
        )
        XCTAssertEqual(
            notice.title(locale: Locale(identifier: "tr")),
            "Yanıtın Max’e ulaşmadı"
        )
        XCTAssertEqual(
            notice.body(locale: Locale(identifier: "tr")),
            "Yanıtın gönderilemedi. Yanıtlamak için Max’i aç."
        )
    }

    /// A 409 is final: the approval was already decided or timed out,
    /// so no notice sends the owner to an empty Approvals list. A proof
    /// failure already opens Approvals, so it earns no notice either.
    func testAlreadyDecidedAndProofFailuresEarnNoNotice() {
        XCTAssertNil(
            approvalDecisionFailureNotice(
                for: MaxClientError.http(statusCode: 409, body: "{}")
            )
        )
        XCTAssertNil(
            approvalDecisionFailureNotice(for: DeviceProofFailure.cancelled)
        )
    }

    /// The notice the adapter posts decodes back to the kind its tap
    /// routes on, and its identifier is stable per approval so repeats
    /// replace instead of stacking.
    func testNoticeUserInfoRoundTripsToItsTapKind() {
        let update = ApprovalDecisionFailureNotice.updateNeeded(side: .mac)
        XCTAssertEqual(
            pushKind(userInfo: update.userInfo(approvalID: "appr_7")),
            .approvalDecisionUpdateNeeded(id: "appr_7", side: .mac)
        )
        let failed = ApprovalDecisionFailureNotice.couldNotSend
        XCTAssertEqual(
            pushKind(userInfo: failed.userInfo(approvalID: "appr_7")),
            .approvalDecisionFailed(id: "appr_7")
        )
        XCTAssertEqual(
            update.requestIdentifier(approvalID: "appr_7"),
            failed.requestIdentifier(approvalID: "appr_7")
        )
        XCTAssertNotEqual(
            failed.requestIdentifier(approvalID: "appr_7"),
            failed.requestIdentifier(approvalID: "appr_8")
        )
    }
}

extension PushTests {

    // MARK: - Tap destinations

    /// A tap never forces the update-needed state: the 426 notice
    /// reconnects through the version gate and opens Approvals, so an
    /// old notice tapped after the owner updated drops nothing.
    func testTapDestinations() {
        XCTAssertEqual(
            pushDestination(for: .approval(id: "a", summary: nil)), .approvals
        )
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionFailed(id: "a")), .approvals
        )
        XCTAssertEqual(pushDestination(for: .runFinished), .feed)
        XCTAssertEqual(pushDestination(for: .runBlocked), .activity)
        XCTAssertEqual(pushDestination(for: .runFailed), .activity)
        XCTAssertEqual(pushDestination(for: .scheduleDisabled), .schedules)
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionUpdateNeeded(id: "a", side: .app)),
            .approvalsAfterVersionGate
        )
        XCTAssertEqual(
            pushDestination(for: .approvalDecisionUpdateNeeded(id: "a", side: .mac)),
            .approvalsAfterVersionGate
        )
    }

    /// When the Approvals list loads, the failed-answer notices of
    /// approvals no longer pending come down; a still-pending
    /// approval keeps its notice and other notifications are untouched.
    func testStaleNoticeIdentifiers() {
        let delivered = [
            approvalDecisionFailureNoticeIdentifier(approvalID: "still-pending"),
            approvalDecisionFailureNoticeIdentifier(approvalID: "decided-elsewhere"),
            approvalDecisionFailureNoticeIdentifier(approvalID: "timed-out"),
            "some-other-notification",
        ]
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["still-pending"],
                pendingLimit: 30,
                deliveredIdentifiers: delivered
            ),
            [
                approvalDecisionFailureNoticeIdentifier(
                    approvalID: "decided-elsewhere"
                ),
                approvalDecisionFailureNoticeIdentifier(approvalID: "timed-out"),
            ]
        )
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: [],
                pendingLimit: 30,
                deliveredIdentifiers: ["some-other-notification"]
            ),
            []
        )
    }

    /// A pending page as long as its limit may have left pending
    /// approvals out, so it takes no notice down; one row fewer is
    /// known to be complete and does.
    func testAFullPendingPageTakesNoNoticeDown() {
        let delivered = [
            approvalDecisionFailureNoticeIdentifier(approvalID: "beyond-the-page")
        ]
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["a", "b", "c"],
                pendingLimit: 3,
                deliveredIdentifiers: delivered
            ),
            []
        )
        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["a", "b"],
                pendingLimit: 3,
                deliveredIdentifiers: delivered
            ),
            delivered
        )
    }
}
