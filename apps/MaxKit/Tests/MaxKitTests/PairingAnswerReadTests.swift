import Foundation
import XCTest

@testable import MaxKit

/// Task 426 review: an answer belongs to the prompt the owner actually
/// saw, with a matching fresh pending read and the same local identity.
final class PairingAnswerReadTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    func testOnlyMatchingFreshReadCanSend() {
        let displayed = request("first")
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [displayed]), .send)
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [displayed], fresh: false), .drop)
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [displayed], sameIdentity: false), .drop)
    }

    func testReplacedRequestAndExpiryAreLapsed() {
        let displayed = request("first")
        let replacement = request("second")
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [replacement]), .lapsed)
        XCTAssertEqual(outcome(displayed, current: nil, pending: [displayed], fresh: false), .lapsed)
        let expired = request("first", expiry: now)
        XCTAssertEqual(outcome(expired, current: expired, pending: [expired]), .lapsed)
    }

    func testChangedDetailsAndAnOlderMissingRecordDoNotLapseACurrentPrompt() {
        let displayed = request("first")
        var changed = displayed
        changed.name = "Updated name"
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [changed]), .drop)
        XCTAssertEqual(outcome(displayed, current: displayed, pending: [], fresh: false), .drop)
    }

    private func outcome(
        _ displayed: PendingDevice, current: PendingDevice?, pending: [PendingDevice],
        fresh: Bool = true, sameIdentity: Bool = true
    ) -> PairingAnswerRead {
        pairingAnswerAfterRead(
            displayed: displayed, current: current, pending: pending,
            fresh: fresh, sameIdentity: sameIdentity, now: now
        )
    }

    private func request(_ timestamp: String, expiry: Date? = nil) -> PendingDevice {
        PendingDevice(
            id: 7, name: "Fixture phone", tailscaleLogin: nil, createdAt: timestamp,
            expiresAt: expiry ?? now.addingTimeInterval(60)
        )
    }
}
