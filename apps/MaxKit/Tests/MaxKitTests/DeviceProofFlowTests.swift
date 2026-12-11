import Foundation
import XCTest
@testable import MaxKit

/// The Full Auto loosening flow and Mac enrollment (task 166), driven
/// through stub closures and a stub engine: no Secure Enclave, Keychain
/// or biometric prompt runs here.
final class DeviceProofFlowTests: XCTestCase {

    // MARK: - When a proof is needed

    func testOnlyAskRiskyToFullAutoLoosens() {
        XCTAssertTrue(approvalModeIsLoosening(from: .askRisky, to: .fullAuto))
        XCTAssertFalse(approvalModeIsLoosening(from: .fullAuto, to: .askRisky))
        XCTAssertFalse(approvalModeIsLoosening(from: .askRisky, to: .askRisky))
        XCTAssertFalse(approvalModeIsLoosening(from: .fullAuto, to: .fullAuto))
    }

    // MARK: - The sign-then-send flow

    func testLooseningSignsTheCanonicalBytesAndSendsTheProof() async throws {
        let stub = FlowStub()
        let proof = try await stub.flow.loosening(
            target: .conversation(id: "42"),
            purpose: .conversationMode,
            old: "ask_risky",
            new: "full_auto",
            revision: nil,
            reason: "test"
        ) { proof in proof }
        XCTAssertEqual(proof, DeviceProof(challengeID: "challenge-1", signature: "c2ln"))
        let signed = await stub.signedBytes
        XCTAssertEqual(
            signed.map { String(decoding: $0, as: UTF8.self) },
            [
                "device-proof/v1\n7\nconversation:42\nask_risky\nfull_auto\nnone\n"
                    + "conversation_mode\nnonce-1\n"
            ]
        )
    }

    func testA403RetriesOnceWithAFreshChallenge() async throws {
        let stub = FlowStub()
        await stub.refuseFirstSend()
        let proof = try await stub.flow.loosening(
            target: .schedule(id: "9"),
            purpose: .scheduleMode,
            old: "ask_risky",
            new: "full_auto",
            revision: nil,
            reason: "test"
        ) { proof in
            try await stub.send(proof)
            return proof
        }
        XCTAssertEqual(proof.challengeID, "challenge-2")
        let challenges = await stub.challengeCount
        let sends = await stub.sentProofs
        XCTAssertEqual(challenges, 2)
        XCTAssertEqual(sends.map(\.challengeID), ["challenge-1", "challenge-2"])
    }

    func testASecond403ThrowsTheTableFailure() async {
        let stub = FlowStub()
        await stub.refuseEverySend()
        do {
            _ = try await stub.flow.loosening(
                target: .conversation(id: "42"),
                purpose: .conversationMode,
                old: "ask_risky",
                new: "full_auto",
                revision: nil,
                reason: "test"
            ) { proof in
                try await stub.send(proof)
                return proof
            }
            XCTFail("expected the second 403 to throw")
        } catch let failure as DeviceProofFailure {
            XCTAssertEqual(failure, .challengeInvalid)
        } catch {
            XCTFail("expected DeviceProofFailure, got \(error)")
        }
    }

    func testACancelledPromptSendsNothing() async {
        let stub = FlowStub()
        await stub.cancelSigning()
        do {
            _ = try await stub.flow.loosening(
                target: .conversation(id: "42"),
                purpose: .conversationMode,
                old: "ask_risky",
                new: "full_auto",
                revision: nil,
                reason: "test"
            ) { proof in
                try await stub.send(proof)
                return proof
            }
            XCTFail("expected the cancel to throw")
        } catch let failure as DeviceProofFailure {
            XCTAssertEqual(failure, .cancelled)
        } catch {
            XCTFail("expected DeviceProofFailure, got \(error)")
        }
        let sends = await stub.sentProofs
        XCTAssertTrue(sends.isEmpty)
    }

    // MARK: - Request shapes

    func testChatPatchCarriesTheProofOnlyWhenGiven() async throws {
        ProofEngine.reset()
        _ = try await makeClient().setApprovalMode(
            conversationID: "42", mode: .fullAuto,
            proof: DeviceProof(challengeID: "challenge-1", signature: "c2ln")
        )
        var body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(ProofEngine.lastMethod, "PATCH")
        XCTAssertEqual(ProofEngine.lastPath, "/v1/conversations/42")
        XCTAssertEqual(body["approval_mode"] as? String, "full_auto")
        let proof = try XCTUnwrap(body["proof"] as? [String: Any])
        XCTAssertEqual(proof["challenge_id"] as? String, "challenge-1")
        XCTAssertEqual(proof["signature"] as? String, "c2ln")

        ProofEngine.reset()
        _ = try await makeClient().setApprovalMode(
            conversationID: "42", mode: .askRisky, proof: nil
        )
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["approval_mode"] as? String, "ask_risky")
        XCTAssertNil(body["proof"])
    }

    func testSchedulePatchSendsOnlyTheModeAndTheProof() async throws {
        ProofEngine.reset()
        _ = try await makeClient().setScheduleApprovalMode(
            scheduleID: "9", mode: .fullAuto,
            proof: DeviceProof(challengeID: "challenge-1", signature: "c2ln")
        )
        XCTAssertEqual(ProofEngine.lastMethod, "PATCH")
        XCTAssertEqual(ProofEngine.lastPath, "/v1/schedules/9")
        let body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(Set(body.keys), ["approval_mode", "proof"])
        XCTAssertEqual(body["approval_mode"] as? String, "full_auto")
    }

    func testEnrollProofKeyRequestShape() async throws {
        ProofEngine.reset()
        try await makeClient().enrollProofKey(publicKey: "cHVi")
        XCTAssertEqual(ProofEngine.lastMethod, "PUT")
        XCTAssertEqual(ProofEngine.lastPath, "/v1/devices/self/proof-key")
        let body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(Set(body.keys), ["proof_public_key"])
        XCTAssertEqual(body["proof_public_key"] as? String, "cHVi")
    }

    // MARK: - Mac enrollment

    func testEnrollmentSkipsWhenAKeyExists() async {
        let outcome = await enrollMacProofKey(
            hasKey: { true },
            createKey: { XCTFail("must not create"); return nil },
            deleteKey: { XCTFail("must not delete") },
            send: { _ in XCTFail("must not send") }
        )
        XCTAssertEqual(outcome, .alreadyEnrolled)
    }

    /// No Secure Enclave or no Touch ID: creating answers nil and
    /// nothing is sent or stored.
    func testEnrollmentSkipsWhenNoKeyCanBeCreated() async {
        let outcome = await enrollMacProofKey(
            hasKey: { false },
            createKey: { nil },
            deleteKey: { XCTFail("must not delete") },
            send: { _ in XCTFail("must not send") }
        )
        XCTAssertEqual(outcome, .unsupported)
    }

    func testEnrollmentDropsTheKeyWhenTheEngineIsTooOld() async {
        let deleted = Flag()
        let outcome = await enrollMacProofKey(
            hasKey: { false },
            createKey: { "cHVi" },
            deleteKey: { deleted.set() },
            send: { _ in throw MaxClientError.http(statusCode: 404, body: "{}") }
        )
        XCTAssertEqual(outcome, .engineTooOld)
        XCTAssertTrue(deleted.isSet)
    }

    func testEnrollmentKeepsTheKeyOnSuccess() async {
        let sent = Flag()
        let outcome = await enrollMacProofKey(
            hasKey: { false },
            createKey: { "cHVi" },
            deleteKey: { XCTFail("must not delete") },
            send: { publicKey in
                XCTAssertEqual(publicKey, "cHVi")
                sent.set()
            }
        )
        XCTAssertEqual(outcome, .enrolled)
        XCTAssertTrue(sent.isSet)
    }

    func testTouchIDUnavailableCopy() {
        XCTAssertEqual(
            touchIDUnavailableText(locale: Locale(identifier: "en")),
            "Touch ID is not available on this Mac"
        )
        XCTAssertEqual(
            touchIDUnavailableText(locale: Locale(identifier: "tr")),
            "Bu Mac'te Touch ID yok"
        )
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ProofEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }
}

/// The flow's side effects as counters: challenges nonce-1, nonce-2, …,
/// a signature that can cancel, and a send that can refuse with the
/// engine's 403 `needs_device_proof`.
private actor FlowStub {
    private(set) var challengeCount = 0
    private(set) var signedBytes: [Data] = []
    private(set) var sentProofs: [DeviceProof] = []
    private var refusalsLeft = 0
    private var signingCancels = false

    nonisolated var flow: DeviceProofFlow {
        DeviceProofFlow(
            currentDeviceID: { 7 },
            createChallenge: { await self.nextChallenge() },
            sign: { bytes, _ in try await self.sign(bytes) },
            hasLocalKey: { true }
        )
    }

    func refuseFirstSend() { refusalsLeft = 1 }
    func refuseEverySend() { refusalsLeft = .max }
    func cancelSigning() { signingCancels = true }

    private func nextChallenge() -> PolicyChallenge {
        challengeCount += 1
        return PolicyChallenge(
            challengeID: "challenge-\(challengeCount)",
            nonce: "nonce-\(challengeCount)",
            expiresAt: "2026-12-11T05:30:00Z"
        )
    }

    private func sign(_ bytes: Data) throws -> String {
        if signingCancels {
            throw DeviceProofFailure.cancelled
        }
        signedBytes.append(bytes)
        return "c2ln"
    }

    func send(_ proof: DeviceProof) throws {
        sentProofs.append(proof)
        if refusalsLeft > 0 {
            refusalsLeft -= 1
            throw MaxClientError.http(
                statusCode: 403,
                body: #"{"detail":{"code":"needs_device_proof","error":"proof"}}"#
            )
        }
    }
}

/// A thread-safe-enough flag for the synchronous enrollment closures.
private final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false

    var isSet: Bool {
        lock.lock()
        defer { lock.unlock() }
        return value
    }

    func set() {
        lock.lock()
        value = true
        lock.unlock()
    }
}

/// Answers the conversation, schedule and enrollment routes, keeping
/// the last request's method, path and body.
private final class ProofEngine: URLProtocol {
    nonisolated(unsafe) private(set) static var lastMethod: String?
    nonisolated(unsafe) private(set) static var lastPath: String?
    nonisolated(unsafe) private(set) static var lastBody: Data?

    static var lastBodyJSON: [String: Any]? {
        guard let lastBody,
            let parsed = try? JSONSerialization.jsonObject(with: lastBody)
        else { return nil }
        return parsed as? [String: Any]
    }

    static func reset() {
        lastMethod = nil
        lastPath = nil
        lastBody = nil
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.lastMethod = request.httpMethod
        Self.lastPath = request.url?.path
        Self.lastBody = request.httpBody ?? Self.read(request.httpBodyStream)
        let (status, body) = Self.answer(path: Self.lastPath ?? "")
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func answer(path: String) -> (Int, String) {
        if path.hasPrefix("/v1/conversations/") {
            return (
                200,
                #"{"id":"42","title":null,"created_at":"2026-12-11T05:00:00Z","#
                    + #""approval_mode":"full_auto","origin":"chat","title_kind":"literal"}"#
            )
        }
        if path.hasPrefix("/v1/schedules/") {
            return (
                200,
                #"{"id":"9","goal_id":null,"prompt":"p","kind":"cron","cron":"0 9 * * *","#
                    + #""run_at":null,"timezone":"Europe/Helsinki","needs_desktop":false,"#
                    + #""approval_mode":"full_auto","provider":"claude-subscription","#
                    + #""enabled":true,"last_slot":null,"created_at":"2026-12-11T05:00:00Z"}"#
            )
        }
        return (204, "")
    }

    private static func read(_ stream: InputStream?) -> Data? {
        guard let stream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(buffer, count: count)
        }
        return data
    }
}
