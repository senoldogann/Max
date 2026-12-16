import Foundation
import Synchronization
import XCTest

@testable import MaxKit

/// Task 426 / M70: maxd invalidates its previous code when it creates a
/// replacement, even if the answer never reaches the Mac.
@MainActor
final class MacPairingRecoveryTests: XCTestCase {
    func testReplacingTheCodeWithdrawsTheOldReceiptWhileTheRequestIsPending() async throws {
        let engine = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: engine.host) }
        let session = DevicesSession(client: engine.client)
        try await issueFirstCode(session, requests: engine.requests)
        XCTAssertNotNil(session.pairingCode)

        let replacing = Task { await session.createPairingCode() }
        defer { replacing.cancel() }
        let refresh = await engine.requests.next("POST /v1/pairing")
        let request = try XCTUnwrap(refresh)

        XCTAssertNil(session.pairingCode)
        XCTAssertTrue(session.isCreatingCode)
        request.answer(status: 500, body: #"{"detail":"fixture failure"}"#)
        await replacing.value
        XCTAssertNil(session.pairingCode)
        XCTAssertFalse(session.isCreatingCode)
        XCTAssertNotNil(session.pairingCodeError)
        XCTAssertNil(session.errorText)
    }

    func testReopeningWaitsForTheDismissedSheetsRequestAndIgnoresItsReceipt() async throws {
        let engine = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: engine.host) }
        let session = DevicesSession(client: engine.client)
        let opening = Task { await session.createPairingCode() }
        defer { opening.cancel() }
        let first = await engine.requests.next("POST /v1/pairing")
        let abandoned = try XCTUnwrap(first)

        session.endPairingSheet()
        let reopening = Task { await session.createPairingCode() }
        defer { reopening.cancel() }
        abandoned.answer(status: 200, body: Self.receipt("closed-sheet"))
        await opening.value
        let second = await engine.requests.next("POST /v1/pairing")
        let replacement = try XCTUnwrap(second)
        XCTAssertNil(session.pairingCode)
        replacement.answer(status: 200, body: Self.receipt("reopened-sheet"))
        await reopening.value
        XCTAssertEqual(session.pairingCode?.code, "reopened-sheet")
        XCTAssertNil(session.errorText)
    }

    private static func receipt(_ code: String) -> String {
        """
        {"code":"\(code)","expires_at":"2030-01-01T10:00:00Z","url":"https://mac.fixture.ts.net"}
        """
    }

    private func issueFirstCode(_ session: DevicesSession, requests: HeldRequests) async throws {
        let opening = Task { await session.createPairingCode() }
        defer { opening.cancel() }
        let arrived = await requests.next("POST /v1/pairing")
        try XCTUnwrap(arrived).answer(
            status: 200,
            body: #"{"code":"fixture-code","expires_at":"2030-01-01T10:00:00Z","url":"https://mac.fixture.ts.net"}"#
        )
        await opening.value
    }
}

#if os(macOS)
    /// Task 426 / M74: the local Secure Enclave key survives a daemon
    /// identity renewal, but the new local device row has no public key.
    @MainActor
    final class MacProofEnrollmentRecoveryTests: XCTestCase {
        func testAnExistingKeyIsEnrolledForTheNewLocalDevice() async {
            let result = await enroll(scenario: "renewed", keyStore: existingKey())
            XCTAssertEqual(result, .enrolled)
        }

        func testAnUnconfirmedEnrollmentDoesNotDiscardTheLocalKey() async {
            let result = await enroll(scenario: "no-receipt", keyStore: existingKey())
            XCTAssertEqual(result, .failed)
        }

        func testPairedIdentityDoesNotReadOrChangeTheMacKey() async {
            let keyStore = DeviceProofKeyStore(
                readBlob: { XCTFail("Paired clients must not inspect the Mac key"); return .absent },
                writeBlob: { _ in XCTFail("Must not write"); return false },
                deleteBlob: { XCTFail("Must not delete") },
                loadBlob: { _ in XCTFail("Must not load"); return .loaded(publicKey: "") },
                makeKey: { XCTFail("Must not create"); return nil }
            )
            let result = await enroll(scenario: "paired", keyStore: keyStore)
            XCTAssertEqual(result, .failed)
        }

        func testRenewedIdentitySignsOnlyOnceAfterEnrollment() async throws {
            let (client, transport) = makeClient(scenario: "proof-sequence")
            defer { transport.invalidateAndCancel() }
            let prompts = PromptCounter()
            let flow = try XCTUnwrap(DeviceProofFlow.liveMac(
                client: client, keyStore: existingKey(),
                signer: { _, _, key in
                    XCTAssertEqual(key, "cHVi")
                    prompts.value.withLock { $0 += 1 }
                    return "fixture-signature"
                }
            ))
            let result = try await flow.loosening(
                target: .conversation(id: "42"), purpose: .conversationMode,
                old: "ask_risky", new: "full_auto", revision: nil, reason: "Fixture"
            ) { proof in
                XCTAssertEqual(proof.challengeID, "fixture-challenge-1")
                XCTAssertEqual(proof.signature, "fixture-signature")
                return "accepted"
            }

            XCTAssertEqual(result, "accepted")
            XCTAssertEqual(prompts.value.withLock { $0 }, 1)
        }

        func testSecretSaveDoesNotTryABearerWhenTheLocalKeyCannotBeConfirmed() async {
            let (client, transport) = makeClient(scenario: "no-receipt")
            defer { transport.invalidateAndCancel() }
            let flow = DeviceProofFlow.live(client: client, keyStore: existingKey())
            do {
                try await flow.saving(requestID: "fixture-request", reason: "Fixture") { _ in
                    XCTFail("An uncertain enrollment must not send a save")
                }
                XCTFail("A fixture refusing the enrollment receipt must stop the action")
            } catch {
                XCTAssertEqual(error as? MaxClientError, .invalidResponse)
            }
        }

        func testRevalidationStopsBeforeSigningWhenTheLocalRowChanges() async throws {
            for change in ["id", "created", "key"] {
                let (client, transport) = makeClient(scenario: "proof-sequence-change-\(change)")
                defer { transport.invalidateAndCancel() }
                let flow = try XCTUnwrap(DeviceProofFlow.liveMac(
                    client: client, keyStore: existingKey(),
                    signer: { _, _, _ in
                        XCTFail("No Touch ID prompt after the local row changed")
                        return "unexpected"
                    }
                ))
                do {
                    try await flow.saving(requestID: "fixture-request", reason: "Fixture") { _ in
                        XCTFail("No save after the local row changed")
                    }
                    XCTFail("The renewed identity must be revalidated before signing (\(change))")
                } catch {
                    XCTAssertEqual(error as? DeviceProofFailure, .revoked, change)
                }
            }
        }

        func testRefusedProofRetriesWithAFreshChallengeForTheSameRow() async throws {
            let (client, transport) = makeClient(scenario: "proof-sequence-retry")
            defer { transport.invalidateAndCancel() }
            let prompts = PromptCounter()
            let sends = PromptCounter()
            let flow = try XCTUnwrap(DeviceProofFlow.liveMac(
                client: client, keyStore: existingKey(),
                signer: { _, _, key in
                    XCTAssertEqual(key, "cHVi")
                    prompts.value.withLock { $0 += 1 }
                    return "fixture-signature"
                }
            ))
            let result = try await flow.loosening(
                target: .conversation(id: "42"), purpose: .conversationMode,
                old: "ask_risky", new: "full_auto", revision: nil, reason: "Fixture"
            ) { proof in
                let send = sends.value.withLock { $0 += 1; return $0 }
                XCTAssertEqual(proof.challengeID, "fixture-challenge-\(send)")
                if send == 1 { throw Self.proofRefused }
                return "accepted"
            }
            XCTAssertEqual(result, "accepted")
            XCTAssertEqual(prompts.value.withLock { $0 }, 2)
            XCTAssertEqual(sends.value.withLock { $0 }, 2)
        }

        func testRefusedProofDoesNotPromptAgainAfterIdentityChanges() async throws {
            let (client, transport) = makeClient(scenario: "proof-sequence-retry-changed")
            defer { transport.invalidateAndCancel() }
            let prompts = PromptCounter()
            let sends = PromptCounter()
            let flow = try XCTUnwrap(DeviceProofFlow.liveMac(
                client: client, keyStore: existingKey(),
                signer: { _, _, _ in
                    prompts.value.withLock { $0 += 1 }
                    return "fixture-signature"
                }
            ))
            do {
                let _: Void = try await flow.loosening(
                    target: .conversation(id: "42"), purpose: .conversationMode,
                    old: "ask_risky", new: "full_auto", revision: nil, reason: "Fixture"
                ) { _ in
                    sends.value.withLock { $0 += 1 }
                    throw Self.proofRefused
                }
                XCTFail("The second attempt must not sign for a changed device")
            } catch {
                XCTAssertEqual(error as? DeviceProofFailure, .revoked)
            }
            XCTAssertEqual(prompts.value.withLock { $0 }, 1)
            XCTAssertEqual(sends.value.withLock { $0 }, 1)
        }

        func testMacWithoutBiometricsIsUnsupported() async {
            let keys = DeviceProofKeyStore(
                readBlob: { .absent },
                writeBlob: { _ in XCTFail("No key should be written"); return false },
                deleteBlob: { XCTFail("No key should be deleted") },
                loadBlob: { _ in XCTFail("No key should be loaded"); return .loaded(publicKey: "") },
                makeKey: { nil }
            )
            let result = await enroll(scenario: "unsupported", keyStore: keys)
            XCTAssertEqual(result, .unsupported)
        }

        func testMissingEnrollmentRouteKeepsTheLocalKey() async {
            let result = await enroll(scenario: "old-engine", keyStore: existingKey())
            XCTAssertEqual(result, .engineTooOld)
        }

        func testLockedKeychainDoesNotCreateOrDiscardAKey() async throws {
            let (client, transport) = makeClient(scenario: "locked")
            defer { transport.invalidateAndCancel() }
            let keys = DeviceProofKeyStore(
                readBlob: { .locked },
                writeBlob: { _ in XCTFail("Locked key must not be overwritten"); return false },
                deleteBlob: { XCTFail("Locked key must not be removed") },
                loadBlob: { _ in XCTFail("Locked key must not be loaded"); return .loaded(publicKey: "") },
                makeKey: { XCTFail("Locked key must not be replaced"); return nil }
            )
            let mac = try XCTUnwrap(MacProofSession(client: client, keyStore: keys))
            do {
                _ = try await mac.enroll()
                XCTFail("A locked key cannot enroll")
            } catch {
                XCTAssertEqual(error as? DeviceProofFailure, .deviceLocked)
            }
        }

        func testInvalidatedKeyIsReplacedBeforeEnrollment() async {
            let removed = PromptCounter()
            let stored = PromptCounter()
            let keys = DeviceProofKeyStore(
                readBlob: { .found(Data([1])) },
                writeBlob: { bytes in
                    XCTAssertEqual(bytes, Data([2]))
                    XCTAssertEqual(removed.value.withLock { $0 }, 1)
                    stored.value.withLock { $0 += 1 }
                    return true
                },
                deleteBlob: { removed.value.withLock { $0 += 1 } },
                loadBlob: { _ in
                    .failed(DeviceProofKeyErrorOutcome(failure: .biometricChanged, deletesKey: true))
                },
                makeKey: { DeviceProofCreatedKey(publicKey: "bmV3", blob: Data([2])) }
            )
            let result = await enroll(scenario: "recreated", keyStore: keys)
            XCTAssertEqual(result, .enrolled)
            XCTAssertEqual(stored.value.withLock { $0 }, 1)
        }

        private nonisolated static let proofRefused = MaxClientError.http(
            statusCode: 403, body: #"{"detail":{"code":"needs_device_proof","error":"Fixture"}}"#
        )

        private func enroll(scenario: String, keyStore: DeviceProofKeyStore) async -> MacProofEnrollment {
            let (client, transport) = makeClient(scenario: scenario)
            defer { transport.invalidateAndCancel() }
            return await enrollMacProofKey(client: client, keyStore: keyStore)
        }

        private func makeClient(scenario: String) -> (MaxClient, URLSession) {
            let config = URLSessionConfiguration.ephemeral
            config.protocolClasses = [RenewedLocalIdentityEngine.self]
            let transport = URLSession(configuration: config)
            let client = MaxClient(
                baseURL: LocalEngine.baseURL(environment: ProcessInfo.processInfo.environment),
                deviceToken: "fixture-\(scenario)-\(UUID())",
                session: transport,
                diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
            )
            return (client, transport)
        }

        private func existingKey() -> DeviceProofKeyStore {
            DeviceProofKeyStore(
                readBlob: { .found(Data([1])) },
                writeBlob: { _ in XCTFail("Existing key must not be rewritten"); return false },
                deleteBlob: { XCTFail("Existing key must not be removed") },
                loadBlob: { _ in .loaded(publicKey: "cHVi") },
                makeKey: { XCTFail("Existing key must not be replaced"); return nil }
            )
        }
    }

    private final class PromptCounter: Sendable {
        let value = Mutex(0)
    }

    private final class RenewedLocalIdentityEngine: URLProtocol {
        private struct ProofProgress {
            var readsAfterEnrollment = 0
            var challenges = 0
        }

        private static let enrolled = Mutex<[String: ProofProgress]>([:])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let path = request.url?.path
            let token = request.value(forHTTPHeaderField: "Authorization") ?? ""
            let paired = token.hasPrefix("Bearer fixture-paired-")
            let proofSequence = token.hasPrefix("Bearer fixture-proof-sequence-")
            let (status, body) = answer(
                method: request.httpMethod, path: path, token: token,
                paired: paired, proofSequence: proofSequence
            )
            let response = HTTPURLResponse(
                url: request.url!, statusCode: status, httpVersion: nil,
                headerFields: ["Content-Type": "application/json"]
            )!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private func answer(
            method: String?, path: String?, token: String, paired: Bool, proofSequence: Bool
        ) -> (Int, String) {
            switch (method, path) {
            case ("GET", "/v1/devices"):
                return (200, Self.deviceRow(token: token, paired: paired))
            case ("PUT", "/v1/devices/self/proof-key"):
                XCTAssertFalse(paired, "Must not enroll through a paired client")
                XCTAssertFalse(token.contains("fixture-unsupported-") || token.contains("fixture-locked-"))
                let wire = try? JSONDecoder().decode([String: String].self, from: HeldEngine.body(of: request))
                let expectedKey = token.contains("fixture-recreated-") ? "bmV3" : "cHVi"
                XCTAssertEqual(wire, ["proof_public_key": expectedKey])
                if token.contains("fixture-old-engine-") { return (404, #"{"detail":"not found"}"#) }
                if proofSequence { Self.enrolled.withLock { $0[token] = ProofProgress() } }
                return (200, token.contains("fixture-no-receipt-") ? #"{"ok":false}"# : #"{"ok":true}"#)
            case ("POST", "/v1/policy/challenges") where proofSequence:
                let challenge = Self.enrolled.withLock { values -> Int in
                    guard var progress = values[token] else { return 0 }
                    progress.challenges += 1
                    values[token] = progress
                    return progress.challenges
                }
                XCTAssertGreaterThan(challenge, 0)
                return (200, """
                    {"challenge_id":"fixture-challenge-\(challenge)","nonce":"fixture-nonce-\(challenge)",
                    "expires_at":"2030-01-01T10:00:00Z"}
                    """)
            default:
                XCTFail("Unexpected request: \(method ?? "") \(path ?? "")")
                return (500, "{}")
            }
        }

        private static func deviceRow(token: String, paired: Bool) -> String {
            let reads = enrolled.withLock { values -> Int in
                guard var progress = values[token] else { return 0 }
                progress.readsAfterEnrollment += 1
                values[token] = progress
                return progress.readsAfterEnrollment
            }
            let kind = paired ? "paired" : "local"
            let id = (reads > 0 && token.contains("change-id")) ||
                (reads > 1 && token.contains("retry-changed")) ? 10 : 9
            let day = reads > 0 && token.contains("change-created") ? 15 : 14
            let hasKey = reads > 0 && !token.contains("change-key")
            return """
                [{"id":\(id),"name":"Fixture Mac","kind":"\(kind)","created_at":"2026-12-\(day)T20:00:00Z",                "last_seen_at":null,"current":true,"proof_key":\(hasKey)}]
                """
        }
    }
#endif
