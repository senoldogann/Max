import Foundation
import XCTest
@testable import MaxKit

/// A tap on the notice that a 426 refused the owner's answer: one decision
/// from the connection's kind and whether an attempt is running. Found by
/// the code review of the tap: it rebuilt every session (cutting a reply
/// that was streaming), raced the first connect of a cold launch, and
/// opened Approvals over the update screen while a reconnect still ran.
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

    /// On the update screen or another unavailable one, the tap changes
    /// nothing, whether or not Try again is running.
    func testAnUnavailableScreenStaysAsItIs() {
        XCTAssertEqual(
            updateNoticeTapAction(connection: .unavailable, isAttemptInFlight: false),
            .nothing
        )
        XCTAssertEqual(
            updateNoticeTapAction(connection: .unavailable, isAttemptInFlight: true),
            .nothing
        )
    }

    /// When the waited-for attempt ends, Approvals opens unless the app
    /// became unavailable: a sheet must not cover that screen.
    func testApprovalsOpenAfterTheAttemptUnlessUnavailable() {
        XCTAssertTrue(opensApprovalsAfterUpdateNoticeTap(connection: .connected))
        XCTAssertTrue(opensApprovalsAfterUpdateNoticeTap(connection: .offline))
        XCTAssertFalse(opensApprovalsAfterUpdateNoticeTap(connection: .unavailable))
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

    /// A connection error, or any other failure, opens Approvals and
    /// changes nothing else.
    func testOtherFailuresOpenApprovals() {
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(URLError(.notConnectedToInternet)), client: client
            ),
            .openApprovals
        )
        XCTAssertEqual(
            updateNoticeVersionVerdict(
                server: .failure(MaxClientError.http(statusCode: 401, body: "")),
                client: client
            ),
            .openApprovals
        )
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
