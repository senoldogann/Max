import Foundation
import LocalAuthentication
import XCTest
@testable import MaxKit

/// The pure device-proof parts: canonical bytes against the fixed vector
/// shared with the engine test, base64url, and the section 5 failure
/// mapping with its en and tr copy. No Secure Enclave, Keychain or
/// biometric prompt runs here; that is checked on the owner's iPhone.
final class DeviceProofTests: XCTestCase {

    // MARK: - Canonical bytes

    /// The vector sent to muse3 for the engine half (task 162): the same
    /// inputs must produce the same 96 bytes on both sides.
    func testCanonicalBytesMatchTheSharedVector() {
        let bytes = deviceProofCanonicalBytes(
            deviceID: 7,
            target: .policy(category: "payment"),
            old: "ask",
            new: "allow",
            revision: 3,
            purpose: .policy,
            nonce: "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        )
        XCTAssertEqual(
            String(decoding: bytes, as: UTF8.self),
            "device-proof/v1\n7\npolicy:payment\nask\nallow\n3\npolicy\n"
                + "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
        )
        XCTAssertEqual(bytes.count, 96)
    }

    /// The chat vector agreed with muse3 for the engine half (task
    /// 165): the same device and nonce as the policy vector.
    func testCanonicalBytesWriteNoneWithoutARevision() {
        let bytes = deviceProofCanonicalBytes(
            deviceID: 7,
            target: .conversation(id: "42"),
            old: "ask_risky",
            new: "full_auto",
            revision: nil,
            purpose: .conversationMode,
            nonce: "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        )
        XCTAssertEqual(
            String(decoding: bytes, as: UTF8.self),
            "device-proof/v1\n7\nconversation:42\nask_risky\nfull_auto\nnone\n"
                + "conversation_mode\nAAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
        )
    }

    /// The schedule vector agreed with muse3 for the engine half
    /// (task 165), on the same device and nonce.
    func testScheduleCanonicalBytesMatchTheSharedVector() {
        let bytes = deviceProofCanonicalBytes(
            deviceID: 7,
            target: .schedule(id: "9"),
            old: "ask_risky",
            new: "full_auto",
            revision: nil,
            purpose: .scheduleMode,
            nonce: "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        )
        XCTAssertEqual(
            String(decoding: bytes, as: UTF8.self),
            "device-proof/v1\n7\nschedule:9\nask_risky\nfull_auto\nnone\n"
                + "schedule_mode\nAAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8\n"
        )
    }

    // MARK: - Base64url

    func testBase64URLHasNoPaddingAndURLSafeAlphabet() {
        XCTAssertEqual(base64URLEncoded(Data([0xFB, 0xFF, 0xFE])), "-__-")
        XCTAssertEqual(base64URLEncoded(Data([0x00])), "AA")
        XCTAssertEqual(
            base64URLEncoded(Data((0..<32).map(UInt8.init))),
            "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        )
    }

    // MARK: - Local failure mapping

    func testLocalAuthenticationMapping() {
        XCTAssertEqual(deviceProofFailure(for: .userCancel), .cancelled)
        // The fallback button is a cancel, never a passcode path.
        XCTAssertEqual(deviceProofFailure(for: .userFallback), .cancelled)
        XCTAssertEqual(deviceProofFailure(for: .systemCancel), .cancelled)
        XCTAssertEqual(deviceProofFailure(for: .authenticationFailed), .authenticationFailed)
        XCTAssertEqual(deviceProofFailure(for: .biometryLockout), .lockout)
        XCTAssertEqual(deviceProofFailure(for: .biometryNotEnrolled), .notEnrolled)
        XCTAssertEqual(deviceProofFailure(for: .biometryNotAvailable), .notAvailable)
        XCTAssertEqual(deviceProofFailure(for: .passcodeNotSet), .notAvailable)
    }

    // MARK: - Engine refusal mapping

    func testEngineRefusalMapping() {
        // One 403 code, two table rows: the local key picks the row.
        XCTAssertEqual(
            deviceProofFailure(statusCode: 403, code: "needs_device_proof", hasLocalKey: true),
            .challengeInvalid
        )
        XCTAssertEqual(
            deviceProofFailure(statusCode: 403, code: "needs_device_proof", hasLocalKey: false),
            .unenrolled
        )
        XCTAssertEqual(
            deviceProofFailure(statusCode: 401, code: nil, hasLocalKey: true),
            .revoked
        )
        XCTAssertEqual(
            deviceProofFailure(statusCode: 412, code: "stale_revision", hasLocalKey: true),
            .staleRevision
        )
        XCTAssertNil(
            deviceProofFailure(statusCode: 403, code: "forbidden", hasLocalKey: true)
        )
        XCTAssertNil(
            deviceProofFailure(statusCode: 500, code: nil, hasLocalKey: true)
        )
    }

    // MARK: - Copy

    func testFailureCopyEnglishAndTurkish() {
        let cases: [(DeviceProofFailure, String, String)] = [
            (
                .cancelled,
                "Biometric check cancelled. Nothing changed.",
                "Biyometrik doğrulama iptal edildi. Hiçbir şey değişmedi."
            ),
            (
                .authenticationFailed,
                "Biometric check failed. Nothing changed.",
                "Biyometrik doğrulama başarısız oldu. Hiçbir şey değişmedi."
            ),
            (
                .lockout,
                "Too many failed attempts. Try again later.",
                "Çok fazla başarısız deneme. Daha sonra yeniden deneyin."
            ),
            (
                .notEnrolled,
                "No Face ID or Touch ID is set up. Set it up to use biometric approval.",
                "Face ID veya Touch ID ayarlı değil. Biyometrik onay için ayarlayın."
            ),
            (
                .notAvailable,
                "Biometric approval is not available on this device.",
                "Bu cihazda biyometrik onay kullanılamıyor."
            ),
            (
                .unenrolled,
                "This device has no biometric approval key. Remove this device on your Mac and pair it again.",
                "Bu cihazda biyometrik onay anahtarı yok. Bu cihazı Mac'inizden kaldırıp yeniden eşleyin."
            ),
            (
                .biometricChanged,
                "Your Face ID or Touch ID changed. Set up biometric approval again.",
                "Face ID veya Touch ID ayarınız değişti. Biyometrik onayı yeniden kurun."
            ),
            (
                .revoked,
                "This device was removed. Pair it again to continue.",
                "Bu cihaz kaldırıldı. Devam etmek için yeniden eşleyin."
            ),
            (
                .challengeInvalid,
                "This approval is unknown, expired, already used, or from another device. Start again.",
                "Bu onay bilinmiyor, süresi doldu, zaten kullanıldı veya başka bir cihazdan geldi. Yeniden başlayın."
            ),
            (
                .deviceLocked,
                "Unlock this device and try again.",
                "Bu cihazın kilidini açıp yeniden deneyin."
            ),
            (
                .staleRevision,
                "Permissions changed just now. Review the current settings and try again.",
                "İzinler az önce değişti. Güncel ayarları inceleyip yeniden deneyin."
            ),
        ]
        for (failure, english, turkish) in cases {
            XCTAssertEqual(
                deviceProofFailureText(failure, locale: Locale(identifier: "en")),
                english,
                "\(failure) en"
            )
            XCTAssertEqual(
                deviceProofFailureText(failure, locale: Locale(identifier: "tr")),
                turkish,
                "\(failure) tr"
            )
        }
    }

    // MARK: - Pairing exchange body

    func testExchangeSendsProofPublicKeyWhenPresent() async throws {
        let body = try await exchangeBody(proofPublicKey: "cHVi")
        XCTAssertEqual(body["proof_public_key"] as? String, "cHVi")
        XCTAssertEqual(body["device_name"] as? String, "iPhone")
    }

    func testExchangeOmitsProofPublicKeyWhenAbsent() async throws {
        let body = try await exchangeBody(proofPublicKey: nil)
        XCTAssertNil(body["proof_public_key"])
    }

    // MARK: - Policy challenge and proof PATCH

    func testCreatePolicyChallenge() async throws {
        PolicyEngine.reset()
        let challenge = try await makeClient().createPolicyChallenge()
        XCTAssertEqual(challenge.challengeID, "challenge-1")
        XCTAssertEqual(
            challenge.nonce, "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        )
        XCTAssertEqual(PolicyEngine.lastMethod, "POST")
        XCTAssertEqual(PolicyEngine.lastPath, "/v1/policy/challenges")
    }

    func testSetPolicyChoiceSendsProofAndRevision() async throws {
        PolicyEngine.reset()
        let policy = try await makeClient().setPolicyChoice(
            .allow,
            for: .payment,
            revision: 3,
            proof: DeviceProof(challengeID: "challenge-1", signature: "c2ln")
        )
        XCTAssertEqual(policy.revision, 4)
        XCTAssertEqual(PolicyEngine.lastMethod, "PATCH")
        XCTAssertEqual(PolicyEngine.lastPath, "/v1/policy/categories/payment")
        XCTAssertEqual(PolicyEngine.lastIfMatch, "\"3\"")
        let body = try XCTUnwrap(PolicyEngine.lastBody)
        let json = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(json["choice"] as? String, "allow")
        let proof = try XCTUnwrap(json["proof"] as? [String: Any])
        XCTAssertEqual(proof["challenge_id"] as? String, "challenge-1")
        XCTAssertEqual(proof["signature"] as? String, "c2ln")
    }

    func testSetPolicyChoiceOmitsProofWhenTightening() async throws {
        PolicyEngine.reset()
        _ = try await makeClient().setPolicyChoice(
            .block, for: .payment, revision: 3, proof: nil
        )
        let body = try XCTUnwrap(PolicyEngine.lastBody)
        let json = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertNil(json["proof"])
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PolicyEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    private func exchangeBody(proofPublicKey: String?) async throws -> [String: Any] {
        ExchangeEngine.reset()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ExchangeEngine.self]
        let session = URLSession(configuration: configuration)
        _ = try await exchangePairing(
            baseURL: try XCTUnwrap(URL(string: "https://mac.tail1234.ts.net:8771")),
            code: "abc123",
            name: "iPhone",
            proofPublicKey: proofPublicKey,
            session: session
        )
        let data = try XCTUnwrap(ExchangeEngine.lastBody)
        return try XCTUnwrap(
            JSONSerialization.jsonObject(with: data) as? [String: Any]
        )
    }
}

/// Answers the pairing exchange and keeps the request body it was sent.
private final class ExchangeEngine: URLProtocol {
    nonisolated(unsafe) private(set) static var lastBody: Data?

    static func reset() {
        lastBody = nil
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.lastBody = request.httpBody ?? Self.read(request.httpBodyStream)
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: 200,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(
            self,
            didLoad: Data(#"{"device_id":7,"token":"secret","status":"pending"}"#.utf8)
        )
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    static func read(_ stream: InputStream?) -> Data? {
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

/// Answers the policy challenge and category routes, keeping the last
/// request's method, path, If-Match header and body.
private final class PolicyEngine: URLProtocol {
    nonisolated(unsafe) private(set) static var lastMethod: String?
    nonisolated(unsafe) private(set) static var lastPath: String?
    nonisolated(unsafe) private(set) static var lastIfMatch: String?
    nonisolated(unsafe) private(set) static var lastBody: Data?

    static func reset() {
        lastMethod = nil
        lastPath = nil
        lastIfMatch = nil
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
        Self.lastIfMatch = request.value(forHTTPHeaderField: "If-Match")
        Self.lastBody = request.httpBody ?? ExchangeEngine.read(request.httpBodyStream)
        let body = Self.lastPath == "/v1/policy/challenges"
            ? #"{"challenge_id":"challenge-1","nonce":"AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8","expires_at":"2026-12-11T04:40:00Z"}"#
            : #"{"revision":4,"categories":[]}"#
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: Self.lastPath == "/v1/policy/challenges" ? 201 : 200,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
