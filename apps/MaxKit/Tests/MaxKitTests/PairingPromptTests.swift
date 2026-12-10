import Foundation
import XCTest

@testable import MaxKit

/// The Mac pairing prompt's state machine: a device is asked about once,
/// devices queue behind the one on screen, and a device that drops out of
/// maxd's pending list is reported as lapsed instead of staying on screen.
final class PairingPromptTests: XCTestCase {
    private let phone = PairingPromptTests.device(7, "iPhone")
    private let pad = PairingPromptTests.device(8, "iPad")
    private let mini = PairingPromptTests.device(9, "iPhone mini")

    func testFirstPendingDeviceIsAskedAndTheRestQueue() {
        let update = applyPendingPairings(.empty, pending: [phone, pad, phone])
        XCTAssertEqual(update.state.asking, phone)
        XCTAssertEqual(update.state.queue, [pad])
        XCTAssertEqual(update.state.seenIDs, [7, 8])
        XCTAssertEqual(update.lapsed, [])
    }

    func testRepeatedPollsAskAboutEachDeviceOnce() {
        let first = applyPendingPairings(.empty, pending: [phone])
        let second = applyPendingPairings(first.state, pending: [phone])
        XCTAssertEqual(second.state, first.state)
        XCTAssertEqual(second.lapsed, [])
    }

    func testDeviceOnScreenThatLeftThePendingListLapsesAndTheNextIsAsked() {
        let first = applyPendingPairings(.empty, pending: [phone, pad])
        let second = applyPendingPairings(first.state, pending: [pad])
        XCTAssertEqual(second.lapsed, [phone])
        XCTAssertEqual(second.state.asking, pad)
        XCTAssertEqual(second.state.queue, [])
    }

    func testQueuedDevicesThatLeftThePendingListLapseInOrder() {
        let first = applyPendingPairings(.empty, pending: [phone, pad, mini])
        let second = applyPendingPairings(first.state, pending: [])
        XCTAssertEqual(second.lapsed, [phone, pad, mini])
        XCTAssertNil(second.state.asking)
        XCTAssertEqual(second.state.queue, [])
    }

    func testLapsedDeviceIsNotAskedAgainIfItReappears() {
        let first = applyPendingPairings(.empty, pending: [phone])
        let lapsed = applyPendingPairings(first.state, pending: [])
        let back = applyPendingPairings(lapsed.state, pending: [phone])
        XCTAssertNil(back.state.asking)
        XCTAssertEqual(back.lapsed, [])
    }

    func testAdvanceAsksTheNextQueuedDevice() {
        let first = applyPendingPairings(.empty, pending: [phone, pad])
        let answered = advancePairingPrompt(first.state)
        XCTAssertEqual(answered.asking, pad)
        XCTAssertEqual(answered.queue, [])
        XCTAssertNil(advancePairingPrompt(answered).asking)
        XCTAssertEqual(advancePairingPrompt(answered).seenIDs, [7, 8])
    }

    func testAnsweredDeviceLeavingThePendingListIsNotReportedAsLapsed() {
        let first = applyPendingPairings(.empty, pending: [phone])
        let answered = advancePairingPrompt(first.state)
        let next = applyPendingPairings(answered, pending: [])
        XCTAssertEqual(next.lapsed, [])
    }

    func testSettlingTheDeviceOnScreenAsksTheNextOne() {
        let first = applyPendingPairings(.empty, pending: [phone, pad])
        let settled = settlePairingPrompt(first.state, id: phone.id)
        XCTAssertEqual(settled.asking, pad)
        XCTAssertEqual(settled.queue, [])
    }

    func testSettlingAfterAPollMovedOnKeepsTheDeviceNowOnScreen() {
        // The owner answered the phone; before the answer returned, a poll
        // saw the phone gone and put the pad on screen.
        let first = applyPendingPairings(.empty, pending: [phone, pad, mini])
        let moved = applyPendingPairings(first.state, pending: [pad, mini])
        XCTAssertEqual(moved.state.asking, pad)
        let settled = settlePairingPrompt(moved.state, id: phone.id)
        XCTAssertEqual(settled.asking, pad)
        XCTAssertEqual(settled.queue, [mini])
    }

    func testSettlingAQueuedDeviceRemovesOnlyThatDevice() {
        let first = applyPendingPairings(.empty, pending: [phone, pad, mini])
        let settled = settlePairingPrompt(first.state, id: pad.id)
        XCTAssertEqual(settled.asking, phone)
        XCTAssertEqual(settled.queue, [mini])
    }

    func testAnAnswerGoesOnlyToTheDeviceItWasGivenFor() {
        let first = applyPendingPairings(.empty, pending: [phone, pad])
        XCTAssertEqual(pairingAnswerTarget(first.state, id: phone.id), phone)
        // The phone lapsed and a poll put the pad on screen before the
        // click was handled: the answer for the phone must not reach the pad.
        let moved = applyPendingPairings(first.state, pending: [pad])
        XCTAssertNil(pairingAnswerTarget(moved.state, id: phone.id))
        XCTAssertNil(pairingAnswerTarget(.empty, id: phone.id))
    }

    func testOnlyA404MeansTheDeviceIsNoLongerPending() {
        XCTAssertTrue(
            isPairingNoLongerPending(MaxClientError.http(statusCode: 404, body: "gone"))
        )
        XCTAssertFalse(
            isPairingNoLongerPending(MaxClientError.http(statusCode: 500, body: "boom"))
        )
        XCTAssertFalse(isPairingNoLongerPending(URLError(.notConnectedToInternet)))
    }

    private static func device(_ id: Int, _ name: String) -> PendingDevice {
        PendingDevice(
            id: id,
            name: name,
            tailscaleLogin: nil,
            createdAt: "2026-12-10T10:29:00+00:00",
            expiresAt: Date(timeIntervalSince1970: 1_796_898_660)
        )
    }
}
