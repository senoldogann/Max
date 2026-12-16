import Foundation
import XCTest
@testable import MaxKit

/// The engine's 403 `needs_device_key` (task 279): once any of the
/// owner's devices has a proof key, a paired device without one cannot
/// save a secret (plain approvals are bearer-only since task 717).
/// The app maps the code to its own failure, never prompts for it, and
/// shows the Settings hint in English and Turkish.
final class DeviceKeyRequiredTests: XCTestCase {

    private static let refusalBody =
        #"{"detail":{"code":"needs_device_key","error":"Turn on Face ID"}}"#

    func testTheCodeParsesToItsReason() {
        let failure = PolicyFailure(statusCode: 403, wire: Data(Self.refusalBody.utf8))
        XCTAssertEqual(failure?.reason, .needsDeviceKey)
    }

    func testTheRefusalMapsToTheFailureWithOrWithoutALocalKey() {
        XCTAssertEqual(
            deviceProofFailure(statusCode: 403, code: "needs_device_key", hasLocalKey: false),
            .needsDeviceKey
        )
        XCTAssertEqual(
            deviceProofFailure(statusCode: 403, code: "needs_device_key", hasLocalKey: true),
            .needsDeviceKey
        )
    }

    func testTheHintInEnglishAndTurkish() {
        XCTAssertEqual(
            deviceProofFailureText(.needsDeviceKey, locale: Locale(identifier: "en")),
            "To approve from this device, remove it on your Mac and pair it again with Face ID or Touch ID on."
        )
        XCTAssertEqual(
            deviceProofFailureText(.needsDeviceKey, locale: Locale(identifier: "tr")),
            "Bu cihazdan onaylamak için onu Mac’inden kaldırıp Face ID veya Touch ID açıkken yeniden eşle."
        )
        XCTAssertEqual(
            looseningFailureText(
                for: DeviceProofFailure.needsDeviceKey, locale: Locale(identifier: "en")
            ),
            "To approve from this device, remove it on your Mac and pair it again with Face ID or Touch ID on."
        )
    }

    /// A secret save refused for want of a key throws the typed failure
    /// after one send: no challenge, no prompt, no retry.
    func testSavingThrowsTheFailureWithoutPrompting() async {
        let stub = KeyRefusalStub()
        do {
            _ = try await stub.flow.saving(
                requestID: "s1", reason: "test"
            ) { proof in
                try await stub.send(proof)
            }
            XCTFail("expected the refusal to throw")
        } catch let failure as DeviceProofFailure {
            XCTAssertEqual(failure, .needsDeviceKey)
        } catch {
            XCTFail("expected DeviceProofFailure, got \(error)")
        }
        let sends = await stub.sends
        let challenges = await stub.challengeCount
        let signatures = await stub.signatureCount
        XCTAssertEqual(sends, [nil])
        XCTAssertEqual(challenges, 0)
        XCTAssertEqual(signatures, 0)
    }

    /// The chat card words the same refusal with the hint too.
    func testTheChatCardShowsTheHint() {
        XCTAssertEqual(
            approvalDecisionErrorText(for: DeviceProofFailure.needsDeviceKey),
            deviceProofFailureText(.needsDeviceKey, locale: .current)
        )
    }
}

/// A flow whose every send answers the engine's 403 `needs_device_key`,
/// counting what it was asked to do.
private actor KeyRefusalStub {
    private(set) var sends: [DeviceProof?] = []
    private(set) var challengeCount = 0
    private(set) var signatureCount = 0

    nonisolated var flow: DeviceProofFlow {
        DeviceProofFlow(
            currentDeviceID: { 7 },
            createChallenge: { await self.nextChallenge() },
            sign: { _, _ in await self.sign() },
            hasLocalKey: { false }
        )
    }

    private func nextChallenge() -> PolicyChallenge {
        challengeCount += 1
        return PolicyChallenge(
            challengeID: "challenge-\(challengeCount)",
            nonce: "nonce-\(challengeCount)",
            expiresAt: "2026-12-11T05:30:00Z"
        )
    }

    private func sign() -> String {
        signatureCount += 1
        return "c2ln"
    }

    func send(_ proof: DeviceProof?) throws {
        sends.append(proof)
        throw MaxClientError.http(
            statusCode: 403,
            body: #"{"detail":{"code":"needs_device_key","error":"Turn on Face ID"}}"#
        )
    }
}
