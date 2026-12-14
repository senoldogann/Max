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
            let result = try await flow.deciding(
                approvalID: "fixture-approval", allow: true, reason: "Fixture"
            ) { proof in
                XCTAssertEqual(proof?.challengeID, "fixture-challenge")
                XCTAssertEqual(proof?.signature, "fixture-signature")
                return "accepted"
            }

            XCTAssertEqual(result, "accepted")
            XCTAssertEqual(prompts.value.withLock { $0 }, 1)
        }

        func testAllowDoesNotTryABearerWhenTheLocalKeyCannotBeConfirmed() async {
            let (client, transport) = makeClient(scenario: "no-receipt")
            defer { transport.invalidateAndCancel() }
            let flow = DeviceProofFlow.live(client: client, keyStore: existingKey())
            do {
                try await flow.deciding(approvalID: "fixture-approval", allow: true, reason: "Fixture") { _ in
                    XCTFail("An uncertain enrollment must not send an allow")
                }
                XCTFail("A fixture refusing the enrollment receipt must stop the action")
            } catch {
                XCTAssertEqual(error as? MaxClientError, .invalidResponse)
            }
        }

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
        private static let enrolled = Mutex<Set<String>>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let path = request.url?.path
            let token = request.value(forHTTPHeaderField: "Authorization") ?? ""
            let paired = token.hasPrefix("Bearer fixture-paired-")
            let proofSequence = token.hasPrefix("Bearer fixture-proof-sequence-")
            let body: String
            switch (request.httpMethod, path) {
            case ("GET", "/v1/devices"):
                let kind = paired ? "paired" : "local"
                let enrolled = Self.enrolled.withLock { $0.contains(token) }
                body = """
                    [{"id":9,"name":"Fixture Mac","kind":"\(kind)","created_at":"2026-12-14T20:00:00Z",\
                    "last_seen_at":null,"current":true,"proof_key":\(enrolled)}]
                    """
            case ("PUT", "/v1/devices/self/proof-key"):
                XCTAssertFalse(paired, "Must not enroll through a paired client")
                let wire = try? JSONDecoder().decode([String: String].self, from: HeldEngine.body(of: request))
                XCTAssertEqual(wire, ["proof_public_key": "cHVi"])
                if proofSequence { _ = Self.enrolled.withLock { $0.insert(token) } }
                body = token.hasPrefix("Bearer fixture-no-receipt-") ? #"{"ok":false}"# : #"{"ok":true}"#
            case ("POST", "/v1/policy/challenges") where proofSequence:
                XCTAssertTrue(Self.enrolled.withLock { $0.contains(token) })
                body = """
                    {"challenge_id":"fixture-challenge","nonce":"fixture-nonce","expires_at":"2030-01-01T10:00:00Z"}
                    """
            default:
                XCTFail("Unexpected request: \(request.httpMethod ?? "") \(path ?? "")")
                client?.urlProtocol(self, didFailWithError: URLError(.unsupportedURL))
                return
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: nil,
                headerFields: ["Content-Type": "application/json"]
            )!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }
#endif
