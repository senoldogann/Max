import Foundation
import XCTest
@testable import MaxKit

/// Loosening on the Permissions screen (task 169): the signed policy
/// change with its revision, the prompt naming the exact change, and
/// which devices may loosen at all. Driven through stub closures; no
/// Secure Enclave, Keychain or biometric prompt runs here.
final class DeviceProofPolicyTests: XCTestCase {
    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")

    // MARK: - The signed policy change

    func testPolicyLooseningSignsTheRevisionAndSendsTheProof() async throws {
        let stub = PolicyFlowStub()
        let reason = policyLooseningPromptReason(
            category: .payment, from: .ask, to: .allow, locale: english
        )
        let proof = try await stub.flow.loosening(
            target: .policy(category: PolicyCategoryID.payment.rawValue),
            purpose: .policy,
            old: PolicyChoice.ask.wireValue ?? "",
            new: PolicyChoice.allow.wireValue ?? "",
            revision: 3,
            reason: reason
        ) { proof in
            try await stub.send(proof)
            return proof
        }
        XCTAssertEqual(proof, DeviceProof(challengeID: "challenge-1", signature: "c2ln"))
        let signed = await stub.signedBytes
        XCTAssertEqual(
            signed.map { String(decoding: $0, as: UTF8.self) },
            ["device-proof/v1\n7\npolicy:payment\nask\nallow\n3\npolicy\nnonce-1\n"]
        )
        let reasons = await stub.signedReasons
        XCTAssertEqual(reasons, ["Change Payments from Ask to Allow"])
    }

    /// The policy route's 403 arrives typed as `.policy`, not as raw
    /// HTTP: it still retries once with a fresh challenge and prompt.
    func testAPolicy403RetriesOnceWithAFreshChallenge() async throws {
        let stub = PolicyFlowStub()
        await stub.refuseFirstSend(
            with: .policy(
                PolicyFailure(
                    statusCode: 403, code: "needs_device_proof", message: "proof"
                )
            )
        )
        let proof = try await loosenPayment(stub)
        XCTAssertEqual(proof.challengeID, "challenge-2")
        let challenges = await stub.challengeCount
        let sends = await stub.sentProofs
        XCTAssertEqual(challenges, 2)
        XCTAssertEqual(sends.map(\.challengeID), ["challenge-1", "challenge-2"])
    }

    /// A second typed 403 throws the section 5 failure, not the refusal.
    func testASecondPolicy403ThrowsTheTableFailure() async {
        let stub = PolicyFlowStub()
        await stub.refuseEverySend(
            with: .policy(
                PolicyFailure(
                    statusCode: 403, code: "needs_device_proof", message: "proof"
                )
            )
        )
        do {
            _ = try await loosenPayment(stub)
            XCTFail("expected the second 403 to throw")
        } catch let failure as DeviceProofFailure {
            XCTAssertEqual(failure, .challengeInvalid)
        } catch {
            XCTFail("expected DeviceProofFailure, got \(error)")
        }
    }

    /// A 412 is not retried and passes through typed, so the screen
    /// reloads the policy as it does for a tightening change.
    func testAPolicy412PassesThroughWithoutRetry() async {
        let stub = PolicyFlowStub()
        let stale = MaxClientError.policy(
            PolicyFailure(statusCode: 412, code: "stale_revision", message: "stale")
        )
        await stub.refuseEverySend(with: stale)
        do {
            _ = try await loosenPayment(stub)
            XCTFail("expected the 412 to throw")
        } catch let error as MaxClientError {
            XCTAssertEqual(error, stale)
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
        let sends = await stub.sentProofs
        XCTAssertEqual(sends.count, 1)
    }

    private func loosenPayment(_ stub: PolicyFlowStub) async throws -> DeviceProof {
        try await stub.flow.loosening(
            target: .policy(category: "payment"),
            purpose: .policy,
            old: "ask",
            new: "allow",
            revision: 3,
            reason: "test"
        ) { proof in
            try await stub.send(proof)
            return proof
        }
    }

    // MARK: - The prompt names the change

    func testPromptReasonNamesCategoryAndChange() {
        XCTAssertEqual(
            policyLooseningPromptReason(
                category: .payment, from: .ask, to: .allow, locale: english
            ),
            "Change Payments from Ask to Allow"
        )
        XCTAssertEqual(
            policyLooseningPromptReason(
                category: .payment, from: .ask, to: .allow, locale: turkish
            ),
            "Ödemeler: Sor → İzin ver"
        )
        XCTAssertEqual(
            policyLooseningPromptReason(
                category: .delete, from: .block, to: .inherit, locale: english
            ),
            "Change Deleting from Block to Default"
        )
    }

    // MARK: - Which devices may loosen

    func testAvailabilityNeedsAKeyAndMacTouchID() {
        let cases:
            [(
                PermissionPolicySurface, DeviceProofKeyPresence, Bool,
                PolicyLooseningAvailability
            )] = [
                (.phone, .present, true, .canSign),
                (.phone, .absent, true, .unenrolled),
                (.phone, .locked, true, .deviceLocked),
                (.phone, .unavailable, true, .unavailable),
                (.mac, .present, true, .canSign),
                // Enrollment has not stored a key on this Mac yet.
                (.mac, .absent, true, .unenrolled),
                // No Touch ID: no key can be created or used there.
                (.mac, .absent, false, .touchIDUnavailable),
                (.mac, .present, false, .touchIDUnavailable),
                (.mac, .locked, true, .deviceLocked),
            ]
        for (surface, presence, biometrics, expected) in cases {
            XCTAssertEqual(
                policyLooseningAvailability(
                    surface: surface, keyPresence: presence,
                    biometricsAvailable: biometrics
                ),
                expected,
                "\(surface) \(presence) biometrics=\(biometrics)"
            )
        }
    }

    func testLooseningEnabledOnlyWhenTheDeviceCanSign() {
        let blocked = PolicyCategory(
            id: .delete, choice: .block,
            effective: PolicyEffects(askRisky: .block, fullAuto: .block)
        )
        for availability in [
            PolicyLooseningAvailability.unenrolled, .touchIDUnavailable, .deviceLocked,
        ] {
            XCTAssertFalse(
                policyChoiceIsEnabled(.allow, for: blocked, availability: availability),
                "\(availability)"
            )
            XCTAssertTrue(
                policyChoiceIsEnabled(.block, for: blocked, availability: availability),
                "\(availability)"
            )
        }
        XCTAssertTrue(
            policyChoiceIsEnabled(.allow, for: blocked, availability: .canSign)
        )
        // Tightening never needs a key.
        let allowed = PolicyCategory(
            id: .webBrowsing, choice: .allow,
            effective: PolicyEffects(askRisky: .allow, fullAuto: .allow)
        )
        XCTAssertTrue(
            policyChoiceIsEnabled(.block, for: allowed, availability: .unenrolled)
        )
    }

    func testFootnoteNamesWhyLooseningIsDisabled() {
        XCTAssertEqual(
            policyLooseningFootnote(availability: .unenrolled, locale: english),
            "This device has no biometric approval key. "
                + "Remove this device on your Mac and pair it again."
        )
        XCTAssertEqual(
            policyLooseningFootnote(availability: .touchIDUnavailable, locale: english),
            "Touch ID is not available on this Mac"
        )
        XCTAssertEqual(
            policyLooseningFootnote(availability: .touchIDUnavailable, locale: turkish),
            "Bu Mac'te Touch ID yok"
        )
        XCTAssertEqual(
            policyLooseningFootnote(availability: .deviceLocked, locale: english),
            "Unlock this device and try again."
        )
        XCTAssertEqual(
            policyLooseningFootnote(availability: .deviceLocked, locale: turkish),
            "Bu cihazın kilidini açıp yeniden deneyin."
        )
        XCTAssertNil(policyLooseningFootnote(availability: .canSign, locale: english))
    }
}

/// The policy flow's side effects as counters: challenges nonce-1,
/// nonce-2, …, the signed bytes and prompt reasons, and a send that can
/// refuse with a typed policy error.
private actor PolicyFlowStub {
    private(set) var challengeCount = 0
    private(set) var signedBytes: [Data] = []
    private(set) var signedReasons: [String] = []
    private(set) var sentProofs: [DeviceProof] = []
    private var refusal: MaxClientError?
    private var refusalsLeft = 0

    nonisolated var flow: DeviceProofFlow {
        DeviceProofFlow(
            currentDeviceID: { 7 },
            createChallenge: { await self.nextChallenge() },
            sign: { bytes, reason in await self.sign(bytes, reason: reason) },
            hasLocalKey: { true }
        )
    }

    func refuseFirstSend(with error: MaxClientError) {
        refusal = error
        refusalsLeft = 1
    }

    func refuseEverySend(with error: MaxClientError) {
        refusal = error
        refusalsLeft = .max
    }

    private func nextChallenge() -> PolicyChallenge {
        challengeCount += 1
        return PolicyChallenge(
            challengeID: "challenge-\(challengeCount)",
            nonce: "nonce-\(challengeCount)",
            expiresAt: "2026-12-11T05:30:00Z"
        )
    }

    private func sign(_ bytes: Data, reason: String) -> String {
        signedBytes.append(bytes)
        signedReasons.append(reason)
        return "c2ln"
    }

    func send(_ proof: DeviceProof) throws {
        sentProofs.append(proof)
        if refusalsLeft > 0, let refusal {
            refusalsLeft -= 1
            throw refusal
        }
    }
}
