import Foundation
import XCTest
@testable import MaxKit

/// The rule that turns a transport error into the tailnet failure. The
/// table is the whole rule, so it is pinned here without a network: the
/// codes that mean "the name did not resolve" become the typed failure,
/// no internet counts only for a tailnet name, and nothing else moves.
final class TailnetReachabilityTests: XCTestCase {

    private let tailnetHost = "max.tail1234.ts.net"

    func testLookupFailuresAreTailnetUnreachableOnAnyHost() {
        for code in [URLError.Code.cannotFindHost, .dnsLookupFailed] {
            XCTAssertEqual(
                tailnetUnreachableFailure(code: code, host: tailnetHost),
                .tailnetUnreachable,
                "\(code) on a tailnet name"
            )
            XCTAssertEqual(
                tailnetUnreachableFailure(code: code, host: "192.168.1.10"),
                .tailnetUnreachable,
                "\(code) on a plain host"
            )
            XCTAssertEqual(
                tailnetUnreachableFailure(code: code, host: nil),
                .tailnetUnreachable,
                "\(code) without a host"
            )
        }
    }

    func testNoInternetIsTailnetOnlyForATailnetName() {
        XCTAssertEqual(
            tailnetUnreachableFailure(code: .notConnectedToInternet, host: tailnetHost),
            .tailnetUnreachable
        )
        XCTAssertNil(
            tailnetUnreachableFailure(code: .notConnectedToInternet, host: "192.168.1.10")
        )
        XCTAssertNil(tailnetUnreachableFailure(code: .notConnectedToInternet, host: nil))
    }

    func testOtherTransportFailuresKeepTheirOwnHandling() {
        let others: [URLError.Code] = [
            .cannotConnectToHost, .networkConnectionLost, .timedOut, .cancelled,
            .secureConnectionFailed, .cannotLoadFromNetwork,
        ]
        for code in others {
            XCTAssertNil(
                tailnetUnreachableFailure(code: code, host: tailnetHost),
                "\(code) is not a tailnet failure"
            )
        }
    }

    func testTailnetHostNeedsTheTsNetSuffix() {
        XCTAssertTrue(isTailnetHost(tailnetHost))
        XCTAssertTrue(isTailnetHost("MAX.TAIL1234.TS.NET"), "host names ignore case")
        XCTAssertFalse(isTailnetHost("ts.net"), "the suffix alone has no name label")
        XCTAssertFalse(isTailnetHost("max.notts.net"))
        XCTAssertFalse(isTailnetHost("max.example.com"))
        XCTAssertFalse(isTailnetHost(""))
        XCTAssertFalse(isTailnetHost(nil))
    }

    /// The chat watch treats a tailnet failure as a lost connection, so a
    /// live chat goes read-only instead of polling into "reachable".
    func testTheFailureCountsAsAConnectionError() {
        XCTAssertTrue(isConnectionError(MaxClientError.tailnetUnreachable))
    }

    /// A name that did not resolve has its own connection state, so the
    /// screen can name Tailscale, and its way back is the ordinary Try again.
    func testTheFailureReachesItsOwnUnavailableState() {
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.tailnetUnreachable),
            .tailnetUnreachable
        )
        XCTAssertEqual(
            resolveConnectionAttempt(outcome: .tailnetUnreachable),
            .unavailableTailnet
        )
        XCTAssertEqual(unavailableAction(transition: .unavailableTailnet), .tryAgain)
    }
}
