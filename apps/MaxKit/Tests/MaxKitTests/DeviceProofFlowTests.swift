import Foundation
import XCTest
@testable import MaxKit

/// The Full Auto loosening flow and Mac enrollment (task 166), driven
/// through stub closures and a stub engine: no Secure Enclave, Keychain
/// or biometric prompt runs here.
final class DeviceProofFlowTests: XCTestCase {

    /// Task 425 review: only a classified engine rejection means removal.
    func testOnlyAnEngineTokenRejectionMapsToARemovedDevice() {
        let proxy = MaxClientError.http(statusCode: 401, body: "unrelated response")
        XCTAssertEqual(DeviceProofFlow.mapped(proxy, hasLocalKey: true) as? MaxClientError, proxy)
        XCTAssertEqual(
            DeviceProofFlow.mapped(.deviceTokenRejected, hasLocalKey: true) as? DeviceProofFailure,
            .revoked
        )
    }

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

    // MARK: - Approval decisions (task 717)

    /// Approving sends the bearer alone: no challenge, no signature, no
    /// prompt, and no proof field in the body.
    func testApprovalDecisionSendsBearerAndNeverSigns() async throws {
        ProofEngine.reset()
        let decided = try await decideApprovalByBearer(
            client: makeClient(), id: "a1", allow: true
        )
        XCTAssertEqual(decided.decidedCredentialKind, "bearer")
        XCTAssertEqual(ProofEngine.requestPaths, ["/v1/approvals/a1/decision"])
        let body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["allow"] as? Bool, true)
        XCTAssertNil(body["proof"])
    }

    /// Task 246: always allowing a site is the one approval decision that
    /// signs, exactly once, over content bound to the exact site, and the
    /// first send already carries the proof.
    func testAlwaysAllowingASiteSignsOnceOverTheBoundContent() async throws {
        let stub = FlowStub()
        let sent = try await stub.flow.alwaysAllowingSite(
            approvalID: "a1", site: "https://example.com", reason: "test"
        ) { proof in
            try await stub.decideSend(proof)
            return proof
        }
        XCTAssertEqual(sent.challengeID, "challenge-1")
        let signed = await stub.signedBytes
        XCTAssertEqual(
            signed.map { String(decoding: $0, as: UTF8.self) },
            [
                "device-proof/v1\n7\napproval:a1\npending\n"
                    + "allowed+site_rule:https://example.com\nnone\n"
                    + "approval_decision\nnonce-1\n"
            ]
        )
        let sends = await stub.decisionSends
        XCTAssertEqual(sends.count, 1)
        XCTAssertEqual(sends[0]?.challengeID, "challenge-1")
    }

    /// Secret saving with a key sends the proof in the first request: no
    /// wasted bearer-only 403 round trip, and one prompt.
    func testSavingWithAKeySendsTheProofFirstWithoutABearerProbe() async throws {
        let stub = FlowStub()
        let sent = try await stub.flow.saving(requestID: "s1", reason: "test") { proof in
            try await stub.decideSend(proof)
            return proof
        }
        XCTAssertEqual(sent?.challengeID, "challenge-1")
        let challenges = await stub.challengeCount
        let sends = await stub.decisionSends
        XCTAssertEqual(challenges, 1)
        XCTAssertEqual(sends.map { $0?.challengeID }, ["challenge-1"])
    }

    /// A keyed save still retries once with a fresh challenge when the
    /// engine refuses the first proof; neither send is a bearer probe.
    func testSavingSendsProofFirstAndRetriesOnceWhenRefused() async throws {
        let stub = FlowStub()
        await stub.refuseFirstSend()
        let sent = try await stub.flow.saving(requestID: "s1", reason: "test") { proof in
            try await stub.decideSend(proof)
            return proof
        }
        XCTAssertEqual(sent?.challengeID, "challenge-2")
        let signed = await stub.signedBytes
        XCTAssertEqual(
            signed.map { String(decoding: $0, as: UTF8.self) },
            [
                "device-proof/v1\n7\nsecret_request:s1\npending\nsaved\nnone\n"
                    + "secret_save\nnonce-1\n",
                "device-proof/v1\n7\nsecret_request:s1\npending\nsaved\nnone\n"
                    + "secret_save\nnonce-2\n",
            ]
        )
        let sends = await stub.decisionSends
        XCTAssertEqual(sends.count, 2)
        XCTAssertEqual(sends.map { $0?.challengeID }, ["challenge-1", "challenge-2"])
    }

    /// A device with no proof key has nothing to sign, so it still saves
    /// by bearer first and never prompts.
    func testSavingWithoutAKeyTriesBearerFirst() async throws {
        let stub = FlowStub(hasLocalKey: false)
        let sent = try await stub.flow.saving(requestID: "s1", reason: "test") { proof in
            try await stub.decideSend(proof)
            return proof
        }
        XCTAssertNil(sent)
        let challenges = await stub.challengeCount
        let sends = await stub.decisionSends
        XCTAssertEqual(challenges, 0)
        XCTAssertEqual(sends, [nil])
    }

    /// The vector the engine pins in test_device_proof.py (task 215):
    /// sorted-key JSON of prompt, cron, timezone and approval_mode,
    /// trimmed and whitespace-collapsed, hashed into the target.
    func testScheduleCreateCanonicalSpecMatchesTheSharedVector() {
        XCTAssertEqual(
            scheduleCreateCanonicalSpec(
                prompt: "  Plan \"x\" ä  ", cron: "0  9 * * 1-5",
                timezone: "Europe/Helsinki", approvalMode: "full_auto"
            ),
            "{\"approval_mode\":\"full_auto\",\"cron\":\"0 9 * * 1-5\","
                + "\"prompt\":\"Plan \\\"x\\\" ä\",\"timezone\":\"Europe/Helsinki\"}"
        )
        XCTAssertEqual(
            scheduleCreateProofTarget(
                prompt: "Plan \"x\" ä", cron: "0 9 * * 1-5",
                timezone: "Europe/Helsinki", approvalMode: "full_auto"
            ),
            "schedule:new:3184f0e95a50a1aece9fa8a3f7ab7324581eeae39e65ae973ff59464fe015c80"
        )
        XCTAssertEqual(
            scheduleCreateCanonicalSpec(
                prompt: "Plan", cron: nil, timezone: "Europe/Helsinki",
                approvalMode: "full_auto"
            ),
            "{\"approval_mode\":\"full_auto\",\"cron\":null,"
                + "\"prompt\":\"Plan\",\"timezone\":\"Europe/Helsinki\"}"
        )
    }

    /// The second shared vector (test_device_proof.py): Unicode
    /// White_Space is trimmed, U+001F is not, controls escape as
    /// lowercase `\u00xx`, and slash, non-ASCII and astral scalars
    /// stay raw UTF-8.
    func testScheduleCreateCanonicalSpecEscapesLikeTheEngine() {
        let prompt = "\u{3000}\u{1F}Tab\tq\"\\/é😀\u{01}\n"
        XCTAssertEqual(
            scheduleCreateCanonicalSpec(
                prompt: prompt, cron: nil, timezone: "Europe/Istanbul", approvalMode: "full_auto"
            ),
            #"{"approval_mode":"full_auto","cron":null,"prompt":"\u001fTab\tq\"\\/é😀\u0001","#
                + #""timezone":"Europe/Istanbul"}"#
        )
        XCTAssertEqual(
            scheduleCreateProofTarget(
                prompt: prompt, cron: nil, timezone: "Europe/Istanbul", approvalMode: "full_auto"
            ),
            "schedule:new:684fbd7ad0ad1f0cdb71aef06b92a4c0aae92cbc30264a1bf98b7cd3e815472f"
        )
        // The cron collapses like Python's `str.split()`, U+001F included.
        XCTAssertEqual(
            scheduleCreateCanonicalSpec(
                prompt: "Plan", cron: "\u{1F}0\u{A0} 9\t*\n* *\u{3000}", timezone: "Etc/UTC",
                approvalMode: "full_auto"
            ),
            #"{"approval_mode":"full_auto","cron":"0 9 * * *","prompt":"Plan","timezone":"Etc/UTC"}"#
        )
    }

    /// The edit vector the engine pins in test_device_proof.py
    /// (task 278): like the create spec, plus kind and run_at as
    /// whole epoch seconds, hashed into `schedule:{id}:<sha256>`.
    func testScheduleEditCanonicalSpecMatchesTheSharedVector() {
        XCTAssertEqual(
            scheduleEditCanonicalSpec(
                prompt: "  Plan \"x\" ä  ", kind: "cron", cron: "0  9 * * 1-5",
                runAt: nil, timezone: "Europe/Helsinki", approvalMode: "full_auto"
            ),
            "{\"approval_mode\":\"full_auto\",\"cron\":\"0 9 * * 1-5\",\"kind\":\"cron\","
                + "\"prompt\":\"Plan \\\"x\\\" ä\",\"run_at\":null,"
                + "\"timezone\":\"Europe/Helsinki\"}"
        )
        XCTAssertEqual(
            scheduleEditProofTarget(
                id: "9", prompt: "Plan \"x\" ä", kind: "cron", cron: "0 9 * * 1-5",
                runAt: nil, timezone: "Europe/Helsinki", approvalMode: "full_auto"
            ),
            "schedule:9:6e279949f89cfdbfc423499778fc2c32484748dec93377a88e890a7f2181361b"
        )
        // The same instant at another offset signs the same seconds.
        XCTAssertEqual(
            scheduleEditCanonicalSpec(
                prompt: "Plan", kind: "once", cron: nil,
                runAt: "2027-01-01T11:00:00+02:00", timezone: "Europe/Helsinki",
                approvalMode: "full_auto"
            ),
            "{\"approval_mode\":\"full_auto\",\"cron\":null,\"kind\":\"once\","
                + "\"prompt\":\"Plan\",\"run_at\":1798794000,"
                + "\"timezone\":\"Europe/Helsinki\"}"
        )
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

    func testDecisionCarriesTheProofOnlyWhenGiven() async throws {
        ProofEngine.reset()
        let decided = try await makeClient().decideApproval(
            id: "a1", allow: true,
            proof: DeviceProof(challengeID: "challenge-1", signature: "c2ln")
        )
        XCTAssertEqual(ProofEngine.lastMethod, "POST")
        XCTAssertEqual(ProofEngine.lastPath, "/v1/approvals/a1/decision")
        var body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["allow"] as? Bool, true)
        let proof = try XCTUnwrap(body["proof"] as? [String: Any])
        XCTAssertEqual(proof["challenge_id"] as? String, "challenge-1")
        XCTAssertEqual(decided.decidedCredentialKind, "bearer")

        ProofEngine.reset()
        _ = try await makeClient().decideApproval(id: "a1", allow: false, proof: nil)
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["allow"] as? Bool, false)
        XCTAssertNil(body["proof"])
        XCTAssertNil(body["always_allow_site"])
    }

    /// Task 246: `always_allow_site` is encoded only when true and the
    /// engine listed the feature; otherwise the key is absent, so an
    /// older engine that forbids unknown fields never receives it.
    func testDecisionEncodesAlwaysAllowSiteOnlyBehindTheFeature() async throws {
        var engine = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        engine.features = ["always_allow_site"]

        ProofEngine.reset()
        _ = try await makeClient().decideApproval(
            id: "a1", allow: true, proof: nil, alwaysAllowSite: true, engine: engine
        )
        var body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["always_allow_site"] as? Bool, true)

        ProofEngine.reset()
        _ = try await makeClient().decideApproval(
            id: "a1", allow: true, proof: nil, alwaysAllowSite: false, engine: engine
        )
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertNil(body["always_allow_site"])

        var older = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        older.features = []
        ProofEngine.reset()
        _ = try await makeClient().decideApproval(
            id: "a1", allow: true, proof: nil, alwaysAllowSite: true, engine: older
        )
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertNil(body["always_allow_site"])

        ProofEngine.reset()
        _ = try await makeClient().decideApproval(
            id: "a1", allow: true, proof: nil, alwaysAllowSite: true
        )
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertNil(body["always_allow_site"])
    }

    func testCreateScheduleCarriesTheProofBesideTheSpec() async throws {
        ProofEngine.reset()
        let spec = ScheduleSpec(
            goalID: nil, prompt: "Plan", kind: .cron, cron: "0 9 * * *", runAt: nil,
            timezone: "Europe/Helsinki", needsDesktop: false, approvalMode: .fullAuto,
            provider: nil, enabled: true
        )
        let intent = UUID()
        _ = try await makeClient().createSchedule(
            spec, proof: DeviceProof(challengeID: "challenge-1", signature: "c2ln"), intent: intent
        )
        XCTAssertEqual(ProofEngine.lastMethod, "POST")
        XCTAssertEqual(ProofEngine.lastPath, "/v1/schedules")
        var body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertEqual(body["approval_mode"] as? String, "full_auto")
        let proof = try XCTUnwrap(body["proof"] as? [String: Any])
        XCTAssertEqual(proof["signature"] as? String, "c2ln")
        XCTAssertEqual(body["id"] as? String, intent.uuidString.lowercased())

        ProofEngine.reset()
        _ = try await makeClient().createSchedule(spec, proof: nil, intent: nil)
        body = try XCTUnwrap(ProofEngine.lastBodyJSON)
        XCTAssertNil(body["proof"])
        XCTAssertNil(body["id"])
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

    func testTouchIDUnavailableCopy() {
        XCTAssertEqual(
            touchIDUnavailableText(locale: Locale(identifier: "en")),
            "Touch ID is not available on this Mac"
        )
        XCTAssertEqual(
            touchIDUnavailableText(locale: Locale(identifier: "tr")),
            "Bu Mac’te Touch ID yok"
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
    nonisolated let hasLocalKey: Bool
    private(set) var challengeCount = 0
    private(set) var signedBytes: [Data] = []
    private(set) var sentProofs: [DeviceProof] = []
    private(set) var decisionSends: [DeviceProof?] = []
    private var refusalsLeft = 0
    private var signingCancels = false

    init(hasLocalKey: Bool = true) {
        self.hasLocalKey = hasLocalKey
    }

    nonisolated var flow: DeviceProofFlow {
        let hasLocalKey = hasLocalKey
        return DeviceProofFlow(
            currentDeviceID: { 7 },
            createChallenge: { await self.nextChallenge() },
            sign: { bytes, _ in try await self.sign(bytes) },
            hasLocalKey: { hasLocalKey }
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

    func decideSend(_ proof: DeviceProof?) throws {
        decisionSends.append(proof)
        if refusalsLeft > 0 {
            refusalsLeft -= 1
            throw MaxClientError.http(
                statusCode: 403,
                body: #"{"detail":{"code":"needs_device_proof","error":"proof"}}"#
            )
        }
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
    nonisolated(unsafe) private(set) static var requestPaths: [String] = []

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
        requestPaths = []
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
        Self.requestPaths.append(Self.lastPath ?? "")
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
        if path == "/v1/devices/self/proof-key" {
            return (200, #"{"ok":true}"#)
        }
        if path.hasPrefix("/v1/conversations/") {
            return (
                200,
                #"{"id":"42","title":null,"created_at":"2026-12-11T05:00:00Z","#
                    + #""approval_mode":"full_auto","origin":"chat","title_kind":"literal"}"#
            )
        }
        if path.hasPrefix("/v1/approvals/") {
            return (
                200,
                #"{"id":"a1","run_id":"r1","tool":"browser_act","#
                    + #""category":"send","categories":["send"],"summary":"Send","#
                    + #""status":"allowed","created_at":"2026-12-11T05:00:00Z","#
                    + #""decided_at":"2026-12-11T05:01:00Z","decided_by_device":7,"#
                    + #""decided_credential_kind":"bearer"}"#
            )
        }
        if path == "/v1/schedules" || path.hasPrefix("/v1/schedules/") {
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
