import Foundation
import XCTest
@testable import MaxKit

/// A tap on the notice that a 426 refused the owner's answer: one decision
/// from the connection's kind and whether an attempt is running. Found by
/// the code review of the tap: it rebuilt every session (cutting a reply
/// that was streaming), raced the first connect of a cold launch, and
/// opened Approvals over the update screen while a reconnect still ran.
/// The waiting-tap consumer, the version check's landing and the 401 case
/// come from re-check 3 of task 390 (task 506): a tap in the turn after
/// Try again was dropped, and a 401 opened Approvals only for the chat
/// watch's next poll to take it away again.
final class UpdateNoticeTapTests: XCTestCase {

    /// Connected and idle: the version is checked with the client the app
    /// has, and every session stays.
    func testConnectedChecksTheVersionAndKeepsTheSessions() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .connected, isAttemptInFlight: false),
            .checkVersionThenOpen
        )
    }

    /// Offline and idle: the reconnect "Try again" runs, then Approvals.
    func testOfflineReconnectsThenOpens() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .offline, isAttemptInFlight: false),
            .reconnectThenOpen
        )
    }

    /// A reconnect is running: the tap starts nothing and waits for it,
    /// whatever kind the connection still shows.
    func testARunningReconnectIsWaitedFor() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .connected, isAttemptInFlight: true),
            .openWhenAttemptEnds
        )
        XCTAssertEqual(
            updateNoticeTapAction(connection: .offline, isAttemptInFlight: true),
            .openWhenAttemptEnds
        )
    }

    /// A cold launch from the notice: the root holds a client it has not
    /// probed yet, and the first connect is the running attempt, so the
    /// tap waits for it instead of connecting a second time.
    func testAColdLaunchWaitsForTheFirstConnect() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .connected, isAttemptInFlight: true),
            .openWhenAttemptEnds
        )
    }

    /// On the update screen or another unavailable one with nothing
    /// running, the tap changes nothing. With an attempt in flight it
    /// waits for that attempt instead: a tap handled in the turn after
    /// Try again was pressed still reads unavailable, and the attempt
    /// it waits for may be the one that makes Approvals openable. An
    /// unavailable end still opens nothing (the consumer's decision).
    func testAnUnavailableScreenStaysAsItIs() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .unavailable, isAttemptInFlight: false),
            .nothing
        )
        XCTAssertEqual(
            updateNoticeTapAction(connection: .unavailable, isAttemptInFlight: true),
            .openWhenAttemptEnds
        )
    }

    /// When the waited-for attempt ends, Approvals opens unless the app
    /// became unavailable: a sheet must not cover that screen.
    func testApprovalsOpenAfterTheAttemptUnlessUnavailable() {
        XCTAssertTrue(opensApprovalsAfterUpdateNoticeTap(connection: .connected))
        XCTAssertTrue(opensApprovalsAfterUpdateNoticeTap(connection: .offline))
        XCTAssertFalse(opensApprovalsAfterUpdateNoticeTap(connection: .unavailable))
    }

    // MARK: - Waiting tap

    /// No tap waiting: the consumer spends nothing, whatever runs or shows.
    func testNoWaitingTapIsSpent() {
        for connection in [UpdateNoticeTapConnection.connected, .offline, .unavailable] {
            for inFlight in [false, true] {
                XCTAssertEqual(
                    updateNoticeWaitingTapAction(
                        opensApprovalsAfterAttempt: false,
                        isAttemptInFlight: inFlight,
                        connection: connection
                    ),
                    .wait
                )
            }
        }
    }

    /// A waiting tap is not spent while its attempt still runs.
    func testAWaitingTapWaitsForItsAttempt() {
        for connection in [UpdateNoticeTapConnection.connected, .offline, .unavailable] {
            XCTAssertEqual(
                updateNoticeWaitingTapAction(
                    opensApprovalsAfterAttempt: true,
                    isAttemptInFlight: true,
                    connection: connection
                ),
                .wait
            )
        }
    }

    /// The attempt ended: the tap is spent, and Approvals opens unless
    /// the app ended unavailable.
    func testAWaitingTapIsSpentWhenItsAttemptEnds() {
        XCTAssertEqual(
            updateNoticeWaitingTapAction(
                opensApprovalsAfterAttempt: true,
                isAttemptInFlight: false,
                connection: .connected
            ),
            .consumeAndOpenApprovals
        )
        XCTAssertEqual(
            updateNoticeWaitingTapAction(
                opensApprovalsAfterAttempt: true,
                isAttemptInFlight: false,
                connection: .offline
            ),
            .consumeAndOpenApprovals
        )
        XCTAssertEqual(
            updateNoticeWaitingTapAction(
                opensApprovalsAfterAttempt: true,
                isAttemptInFlight: false,
                connection: .unavailable
            ),
            .consumeOnly
        )
    }

    // MARK: - Version check

    private let client = ClientVersion(apiVersion: 3)

    private func server(_ apiVersion: Int) -> Result<VersionOut, any Error> {
        .success(VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0"))
    }

    func testMatchingVersionsOpenApprovals() {
        XCTAssertEqual(
            updateNoticeVersionVerdict(server: server(3), client: client), .openApprovals
        )
    }

    func testAMismatchNamesTheSideToUpdate() {
        XCTAssertEqual(
            updateNoticeVersionVerdict(server: server(2), client: client),
            .updateNeeded(.mac)
        )
        XCTAssertEqual(
            updateNoticeVersionVerdict(server: server(4), client: client),
            .updateNeeded(.app)
        )
    }

    /// A 426 to the version call names its side, as at connect.
    func testA426NamesItsSide() {
        let body = #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":2}}"#
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(MaxClientError.http(statusCode: 426, body: body)),
                client: client
            ),
            .updateNeeded(.mac)
        )
    }

    /// A connection error, or any other failure but a 401 or a 426,
    /// opens Approvals and changes nothing else.
    func testOtherFailuresOpenApprovals() {
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(URLError(.notConnectedToInternet)), client: client
            ),
            .openApprovals
        )
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(MaxClientError.http(statusCode: 500, body: "")),
                client: client
            ),
            .openApprovals
        )
    }

    /// A 401 from the version call is a rejected token, not an open:
    /// Approvals would only be taken away by the chat watch's next poll.
    func testA401IsATokenRejection() {
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(MaxClientError.http(statusCode: 401, body: "")),
                client: client
            ),
            .tokenRejected
        )
    }

    // MARK: - Version landing

    /// The client the check asked through is still the connection's:
    /// the verdict lands as itself.
    func testTheVerdictLandsOnTheSameClient() {
        XCTAssertEqual(
            updateNoticeVersionLanding(isSameClient: true, verdict: .openApprovals),
            .openApprovals
        )
        XCTAssertEqual(
            updateNoticeVersionLanding(isSameClient: true, verdict: .updateNeeded(.mac)),
            .unavailable(.mac)
        )
        XCTAssertEqual(
            updateNoticeVersionLanding(isSameClient: true, verdict: .updateNeeded(.app)),
            .unavailable(.app)
        )
        XCTAssertEqual(
            updateNoticeVersionLanding(isSameClient: true, verdict: .tokenRejected),
            .tokenRejected
        )
    }

    /// Another attempt replaced the client while the check ran: every
    /// verdict is dropped and the tap defers to that attempt.
    func testAReplacedClientDefersToTheAttempt() {
        for verdict in [
            UpdateNoticeVersionVerdict.openApprovals, .updateNeeded(.mac),
            .updateNeeded(.app), .tokenRejected,
        ] {
            XCTAssertEqual(
                updateNoticeVersionLanding(isSameClient: false, verdict: verdict),
                .deferToAttempt
            )
        }
    }

    // MARK: - Fallback warning

    /// The fallback warning logs at most the first 512 characters of a
    /// 426 body, since a proxy's 426 can be a whole page.
    func testTheLoggedBodyIsCapped() {
        let page = String(repeating: "x", count: 2_000)
        XCTAssertEqual(loggedBody(page).count, 512)
        XCTAssertEqual(loggedBody("short"), "short")
    }
}
