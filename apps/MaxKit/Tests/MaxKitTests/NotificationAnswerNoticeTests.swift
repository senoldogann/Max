import Foundation
import XCTest
@testable import MaxKit

/// An answer given on an approval notification must end in a notice the
/// owner sees, never in silence (task 532, found in the review of the
/// approval notification path after PR #351):
/// 1. a Deny on a silent network waited the URL loading default of 60 s,
///    past the about 30 s iOS gives a background action, so the app was
///    suspended before the failure notice could be posted;
/// 2. tapping the "couldn't send" notice on the update screen opened
///    Approvals over it;
/// 3. the notice of an approval still waiting must stay until that
///    approval is decided or gone.
final class NotificationAnswerNoticeTests: XCTestCase {

    // MARK: - 1. The timeout inside the background budget

    /// A decision from a notification action fails inside the background
    /// time iOS gives, with room left to post the notice; one from the app
    /// keeps the URL loading default, as every other write does.
    func testANotificationActionDecisionTimesOutInsideTheBackgroundBudget() throws {
        let timeout = try XCTUnwrap(approvalDecisionTimeout(origin: .notificationAction))
        XCTAssertEqual(timeout, 20)
        XCTAssertLessThan(timeout, notificationActionBackgroundBudget)
        XCTAssertGreaterThanOrEqual(notificationActionBackgroundBudget - timeout, 10)
        XCTAssertNil(approvalDecisionTimeout(origin: .inApp))
    }

    /// A maxd that never answers: the Deny POST waits under the
    /// notification timeout, not the 60 s default. When URL loading ends
    /// that wait (delivered here as the `.timedOut` it reports, so the
    /// test never sleeps), the failure earns the "couldn't send" notice
    /// and is queued for the next connection.
    func testADenyFromANotificationWaitsUnderTheNotificationTimeout() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let timeout = approvalDecisionTimeout(origin: .notificationAction)

        let deny = Task {
            try await client.decideApproval(
                id: "appr-1", allow: false, proof: nil, timeout: timeout
            )
        }
        let arrived = await requests.next("POST /v1/approvals/appr-1/decision")
        let held = try XCTUnwrap(arrived, "the Deny never reached maxd")
        XCTAssertEqual(held.timeoutInterval, 20)
        XCTAssertLessThan(held.timeoutInterval, notificationActionBackgroundBudget)
        XCTAssertFalse(requests.isStopped(held), "the held request ended early")

        held.fail(.timedOut)
        do {
            _ = try await deny.value
            XCTFail("a request that timed out delivered a decision")
        } catch {
            XCTAssertEqual(approvalDecisionFailureNotice(for: error), .couldNotSend)
            XCTAssertEqual(approvalDecisionSendOutcome(for: error), .retryLater)
        }
    }

    /// A decision from the app sets no timeout of its own: the request
    /// carries the URL loading default.
    func testAnInAppDecisionKeepsTheDefaultTimeout() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }

        let decide = Task {
            try await client.decideApproval(id: "appr-2", allow: false, proof: nil)
        }
        let arrived = await requests.next("POST /v1/approvals/appr-2/decision")
        let held = try XCTUnwrap(arrived, "the decision never reached maxd")
        let defaultTimeout = URLRequest(url: URL(string: "http://\(host)")!).timeoutInterval
        XCTAssertEqual(held.timeoutInterval, defaultTimeout)
        held.fail(.timedOut)
        _ = try? await decide.value
    }

    // MARK: - 2. The update screen stays

    /// On the update screen, a tap that would open Approvals goes through
    /// the version gate, which leaves an unavailable screen as it is and,
    /// with a reconnect running, waits and opens nothing if that reconnect
    /// ends on the update screen again.
    func testAnApprovalsTapKeepsTheUpdateScreen() {
        let routed = pushDestinationOnScreen(.approvals, isUpdateScreenShowing: true)
        XCTAssertEqual(routed, .approvalsAfterVersionGate)
        XCTAssertEqual(
            updateNoticeTapAction(connection: .unavailable, isAttemptInFlight: false),
            .nothing
        )
        XCTAssertEqual(
            updateNoticeWaitingTapAction(
                opensApprovalsAfterAttempt: true, isAttemptInFlight: false,
                connection: .unavailable
            ),
            .consumeOnly
        )
    }

    /// The "couldn't send" notice and an approval push both ask for
    /// Approvals, so both keep the update screen.
    func testTheCouldNotSendNoticeAndTheApprovalPushAskForApprovals() {
        let notice = pushKind(
            userInfo: ApprovalDecisionFailureNotice.couldNotSend.userInfo(approvalID: "appr-3")
        )
        XCTAssertEqual(notice.map(pushDestination(for:)), .approvals)
        let approval = pushKind(userInfo: [
            "kind": "approval", "approval_id": "appr-3", "summary": "Send the email",
        ])
        XCTAssertEqual(approval.map(pushDestination(for:)), .approvals)
    }

    /// Off the update screen every tap opens what it asked for, and on it
    /// only Approvals is rerouted.
    func testOtherTapsAndOtherScreensAreUnchanged() {
        let destinations: [PushDestination] = [
            .approvals, .activity, .schedules, .approvalsAfterVersionGate,
            .conversation("conv-1", runID: "run-1"), .soulAndMemory(showing: .soul),
        ]
        for destination in destinations {
            XCTAssertEqual(
                pushDestinationOnScreen(destination, isUpdateScreenShowing: false), destination
            )
        }
        for destination in destinations where destination != .approvals {
            XCTAssertEqual(
                pushDestinationOnScreen(destination, isUpdateScreenShowing: true), destination
            )
        }
    }

    // MARK: - 3. A notice goes with its own approval

    /// With the identifiers the app posts its notices under, loading
    /// Approvals takes down only the notice of an approval that is no
    /// longer pending: both kinds of notice for a waiting approval stay,
    /// and other notifications are never named.
    func testOnlyTheNoticeOfADecidedApprovalComesDown() {
        let waiting = ApprovalDecisionFailureNotice.couldNotSend
            .requestIdentifier(approvalID: "waiting")
        let waitingUpdate = ApprovalDecisionFailureNotice.updateNeeded(side: .app)
            .requestIdentifier(approvalID: "waiting-update")
        let decided = ApprovalDecisionFailureNotice.couldNotSend
            .requestIdentifier(approvalID: "decided")
        let reply = notificationReplyNoticeIdentifier(messageID: UUID())
        let delivered = [waiting, waitingUpdate, decided, reply, "approval-waiting"]

        XCTAssertEqual(
            staleApprovalDecisionNoticeIdentifiers(
                pendingApprovalIDs: ["waiting", "waiting-update"],
                pendingLimit: 30,
                deliveredIdentifiers: delivered
            ),
            [decided]
        )
    }
}
