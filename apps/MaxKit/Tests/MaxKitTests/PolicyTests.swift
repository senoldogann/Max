import Foundation
import XCTest
@testable import MaxKit

final class PolicyTests: XCTestCase {
    /// The example body from decision 1040.
    private let sample = #"""
    {"revision":3,"categories":[
      {"id":"web_browsing","choice":"inherit","effective":{"ask_risky":"allow","full_auto":"allow"}},
      {"id":"payment","choice":"ask","effective":{"ask_risky":"ask","full_auto":"ask"}},
      {"id":"send","choice":"block","effective":{"ask_risky":"block","full_auto":"block"}}]}
    """#

    func testDecodesTheDecisionExample() throws {
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(sample.utf8))
        XCTAssertEqual(policy.revision, 3)
        XCTAssertEqual(policy.categories.map(\.id.rawValue), ["web_browsing", "payment", "send"])
        XCTAssertEqual(policy.categories.map(\.choice), [.inherit, .ask, .block])
        let payment = try XCTUnwrap(policy.category(.payment))
        XCTAssertEqual(payment.effective.askRisky, .ask)
        let send = try XCTUnwrap(policy.category(.send))
        XCTAssertEqual(send.effective.fullAuto, .block)
        XCTAssertNil(policy.category(.memory))
    }

    func testUnknownCategoryKeepsItsRawID() throws {
        let wire = #"""
        {"revision":1,"categories":[
          {"id":"future_area","choice":"allow","effective":{"ask_risky":"allow","full_auto":"allow"}}]}
        """#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        let id = try XCTUnwrap(policy.categories.first).id
        XCTAssertEqual(id, .unknown("future_area"))
        XCTAssertEqual(id.rawValue, "future_area")
        XCTAssertFalse(id.isRisky)
    }

    /// Task 320: `run_commands` decodes as its own risky category, in the
    /// policy and on an approval, instead of reading as unknown.
    func testRunCommandsDecodesInThePolicyAndOnAnApproval() throws {
        let wire = #"""
        {"revision":2,"categories":[
          {"id":"run_commands","choice":"inherit","effective":{"ask_risky":"ask","full_auto":"allow"}}]}
        """#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        let row = try XCTUnwrap(policy.category(.runCommands))
        XCTAssertEqual(row.id.rawValue, "run_commands")
        XCTAssertTrue(row.id.isRisky)
        XCTAssertEqual(row.effective.askRisky, .ask)
        XCTAssertEqual(PolicyCategoryID.catalogOrder.last, .runCommands)

        let category = try JSONDecoder().decode(
            ApprovalCategory.self, from: Data(#""run_commands""#.utf8)
        )
        XCTAssertEqual(category, .runCommands)
        XCTAssertFalse(category.isUnknown)
        XCTAssertEqual(category.rawValue, "run_commands")
    }

    func testUnknownChoiceDecodesAsInvalid() throws {
        let wire = #"""
        {"revision":1,"categories":[
          {"id":"memory","choice":"temporary","effective":{"ask_risky":"ask","full_auto":"ask"}}]}
        """#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        let choice = try XCTUnwrap(policy.categories.first).choice
        XCTAssertEqual(choice, .invalid)
        XCTAssertNil(choice.wireValue)
    }

    /// A newer engine's effect is not a rule this build knows, so it reads
    /// as Block rather than widening what runs.
    func testUnknownEffectFailsClosedAsBlock() throws {
        let wire = #"""
        {"revision":1,"categories":[
          {"id":"memory","choice":"inherit","effective":{"ask_risky":"review","full_auto":"allow"}}]}
        """#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        let effects = try XCTUnwrap(policy.categories.first).effective
        XCTAssertEqual(effects.askRisky, .block)
        XCTAssertEqual(effects.fullAuto, .allow)
    }

    /// The whole table: eight categories, five current choices and four
    /// choices a change can send.
    func testLooseningTableCoversEveryCategoryAndChoice() {
        for id in PolicyCategoryID.catalogOrder {
            for current in PolicyChoice.allCases {
                for updated in PolicyChoice.allCases where updated != .invalid {
                    let category = PolicyCategory(
                        id: id,
                        choice: current,
                        effective: PolicyEffects(askRisky: .allow, fullAuto: .allow)
                    )
                    XCTAssertEqual(
                        isLoosening(category: category, newChoice: updated),
                        expectedLoosening(
                            current: current, updated: updated, risky: id.isRisky
                        ),
                        "\(id.rawValue): \(current.rawValue) -> \(updated.rawValue)"
                    )
                }
            }
        }
    }

    func testNamedLooseningExamples() {
        func loosen(_ id: PolicyCategoryID, _ current: PolicyChoice, _ updated: PolicyChoice) -> Bool {
            isLoosening(
                category: PolicyCategory(
                    id: id, choice: current,
                    effective: PolicyEffects(askRisky: .allow, fullAuto: .allow)
                ),
                newChoice: updated
            )
        }
        // Inherit asks for Payment, so allowing it loosens Ask Risky.
        XCTAssertTrue(loosen(.payment, .inherit, .allow))
        // Inherit allows Web browsing, so allowing it changes nothing.
        XCTAssertFalse(loosen(.webBrowsing, .inherit, .allow))
        // Block to Ask is still a loosening.
        XCTAssertTrue(loosen(.delete, .block, .ask))
        // Ask to Block always tightens.
        XCTAssertFalse(loosen(.memory, .ask, .block))
        // A corrupt stored value fails closed as Block, so sending Allow
        // would loosen it.
        XCTAssertTrue(loosen(.send, .invalid, .allow))
    }

    func testPatchSendsTheRevisionInIfMatch() async throws {
        let client = makeClient()
        PolicyEngine.body = sample
        _ = try await client.setPolicyChoice(.block, for: .send, revision: 7, proof: nil)
        let request = try XCTUnwrap(PolicyEngine.requests.first)
        XCTAssertEqual(request.method, "PATCH")
        XCTAssertEqual(request.path, "/v1/policy/categories/send")
        XCTAssertEqual(request.ifMatch, "\"7\"")
    }

    /// Task 246: stored per-site rules ride the policy read, and an
    /// engine without the field decodes as having none.
    func testDecodesSiteRulesAndTheirAbsence() throws {
        let wire = #"{"revision":4,"categories":[],"site_rules":[{"scheme":"https","host":"example.com"},{"scheme":"http","host":"a.example"}]}"#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        XCTAssertEqual(policy.siteRules.map(\.site), ["https://example.com", "http://a.example"])
        let older = try JSONDecoder().decode(PermissionPolicy.self, from: Data(sample.utf8))
        XCTAssertTrue(older.siteRules.isEmpty)
    }

    /// Task 830: the Never ask field rides the policy read, and an
    /// engine that omits it (off, or older) decodes as off.
    func testDecodesNeverAskAndItsAbsence() throws {
        let wire = #"{"revision":5,"categories":[],"never_ask":true}"#
        let policy = try JSONDecoder().decode(PermissionPolicy.self, from: Data(wire.utf8))
        XCTAssertTrue(policy.neverAsk)
        let older = try JSONDecoder().decode(PermissionPolicy.self, from: Data(sample.utf8))
        XCTAssertFalse(older.neverAsk)
    }

    func testSetNeverAskSendsPatchWithTheRevision() async throws {
        let client = makeClient()
        PolicyEngine.body = sample
        _ = try await client.setNeverAsk(false, revision: 7, proof: nil, engine: neverAskEngine)
        let request = try XCTUnwrap(PolicyEngine.requests.first)
        XCTAssertEqual(request.method, "PATCH")
        XCTAssertEqual(request.path, "/v1/policy/never-ask")
        XCTAssertEqual(request.ifMatch, "\"7\"")
    }

    /// An engine without the `never_ask` feature never receives the call.
    func testSetNeverAskRefusesAnEngineWithoutTheFeature() async {
        let client = makeClient()
        do {
            _ = try await client.setNeverAsk(
                true, revision: 7, proof: nil,
                engine: VersionOut(apiVersion: 3, engineVersion: "0.1.0")
            )
            XCTFail("a missing feature must throw")
        } catch is EngineCapabilityMissing {}
        catch { XCTFail("expected EngineCapabilityMissing, got \(error)") }
        XCTAssertTrue(PolicyEngine.requests.isEmpty)
    }

    private var neverAskEngine: VersionOut {
        var engine = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        engine.features = ["never_ask"]
        return engine
    }

    /// While the mode is on, Ask shows as Allow and Block stays Block;
    /// only the Block choice stays editable, in both directions.
    func testNeverAskEffectAndChoiceLock() {
        XCTAssertEqual(neverAskEffect(.ask, neverAsk: true), .allow)
        XCTAssertEqual(neverAskEffect(.allow, neverAsk: true), .allow)
        XCTAssertEqual(neverAskEffect(.block, neverAsk: true), .block)
        XCTAssertEqual(neverAskEffect(.ask, neverAsk: false), .ask)

        XCTAssertTrue(neverAskLocksChoice(from: .ask, to: .allow, neverAsk: true))
        XCTAssertTrue(neverAskLocksChoice(from: .inherit, to: .ask, neverAsk: true))
        XCTAssertFalse(neverAskLocksChoice(from: .ask, to: .block, neverAsk: true))
        XCTAssertFalse(neverAskLocksChoice(from: .block, to: .ask, neverAsk: true))
        XCTAssertFalse(neverAskLocksChoice(from: .ask, to: .ask, neverAsk: true))
        XCTAssertFalse(neverAskLocksChoice(from: .ask, to: .allow, neverAsk: false))
        XCTAssertEqual(DeviceProofTarget.neverAsk.wireValue, "policy:never_ask")
    }

    func testRemoveSiteRuleSendsDeleteWithTheRevision() async throws {
        let client = makeClient()
        PolicyEngine.body = sample
        _ = try await client.removeSiteRule(
            SiteRule(scheme: "https", host: "example.com"), revision: 7, engine: siteRuleEngine
        )
        let request = try XCTUnwrap(PolicyEngine.requests.first)
        XCTAssertEqual(request.method, "DELETE")
        XCTAssertEqual(request.path, "/v1/policy/site-rules/https/example.com")
        XCTAssertEqual(request.ifMatch, "\"7\"")
    }

    /// A host that would change the path is refused before any request.
    func testRemoveSiteRuleRefusesAHostThatWouldChangeThePath() async throws {
        let client = makeClient()
        let rule = SiteRule(scheme: "https", host: "../devices/x")
        do {
            _ = try await client.removeSiteRule(rule, revision: 7, engine: siteRuleEngine)
            XCTFail("a path-changing host must throw")
        } catch MaxClientError.invalidURL {}
        XCTAssertTrue(PolicyEngine.requests.isEmpty)
    }

    private var siteRuleEngine: VersionOut {
        var engine = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        engine.features = ["always_allow_site"]
        return engine
    }

    func testPolicyReadsThePolicyPath() async throws {
        let client = makeClient()
        PolicyEngine.body = sample
        let policy = try await client.policy()
        XCTAssertEqual(policy.revision, 3)
        let request = try XCTUnwrap(PolicyEngine.requests.first)
        XCTAssertEqual(request.method, "GET")
        XCTAssertEqual(request.path, "/v1/policy")
    }

    func testStaleRevisionMapsToTypedFailure() async throws {
        let failure = try await policyError(
            status: 412,
            body: #"{"detail":{"code":"stale_revision","error":"the policy changed"}}"#
        )
        XCTAssertEqual(failure.reason, .staleRevision)
        XCTAssertEqual(failure.code, "stale_revision")
        XCTAssertEqual(failure.message, "the policy changed")
        XCTAssertEqual(failure.statusCode, 412)
    }

    func testNeedsDeviceProofMapsToTypedFailure() async throws {
        let failure = try await policyError(
            status: 403,
            body: #"{"detail":{"code":"needs_device_proof","error":"confirm with Touch ID"}}"#
        )
        XCTAssertEqual(failure.reason, .needsDeviceProof)
        XCTAssertEqual(failure.statusCode, 403)
    }

    func testUnknownCategoryOnTheEngineMapsToTypedFailure() async throws {
        let failure = try await policyError(
            status: 422,
            body: #"{"detail":{"code":"unknown_category","error":"no such category"}}"#
        )
        XCTAssertEqual(failure.reason, .unknownCategory)
        XCTAssertEqual(failure.statusCode, 422)
    }

    /// A refusal the caller cannot handle stays an HTTP failure.
    func testServerErrorStaysAnHTTPFailure() async {
        let client = makeClient()
        PolicyEngine.status = 500
        PolicyEngine.body = #"{"detail":{"code":"boom","error":"server error"}}"#
        do {
            _ = try await client.setPolicyChoice(.ask, for: .memory, revision: 2, proof: nil)
            XCTFail("a 500 must throw")
        } catch let error as MaxClientError {
            guard case .http(let statusCode, _) = error else {
                return XCTFail("expected http, got \(error)")
            }
            XCTAssertEqual(statusCode, 500)
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
    }

    /// A stored value this build does not know never reaches the engine.
    func testInvalidChoiceThrowsWithoutARequest() async {
        let client = makeClient()
        do {
            _ = try await client.setPolicyChoice(.invalid, for: .memory, revision: 1, proof: nil)
            XCTFail("an invalid choice must not be sent")
        } catch let error as MaxClientError {
            guard case .policy(let failure) = error else {
                return XCTFail("expected policy, got \(error)")
            }
            XCTAssertEqual(failure.reason, .unknownChoice)
            XCTAssertTrue(PolicyEngine.requests.isEmpty)
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
    }

    func testLabelsReadInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(policyCategoryTitle(.desktopControl, locale: english), "Mac control")
        XCTAssertEqual(policyCategoryTitle(.desktopControl, locale: turkish), "Mac’i kontrol etme")
        XCTAssertEqual(policyCategoryTitle(.unknown("future_area"), locale: turkish), "future_area")
        XCTAssertEqual(policyChoiceLabel(.inherit, locale: turkish), "Varsayılan")
        XCTAssertEqual(policyChoiceLabel(.ask, locale: english), "Ask")
        XCTAssertEqual(policyChoiceLabel(.invalid, locale: turkish), "Engelle")
        // Nouns, so a title never reads as a command ("Silme" is also "Don't delete").
        XCTAssertEqual(policyCategoryTitle(.send, locale: turkish), "Gönderim")
        XCTAssertEqual(policyCategoryTitle(.delete, locale: turkish), "Silme işlemleri")
        XCTAssertEqual(policyCategoryTitle(.payment, locale: english), "Payments")
        XCTAssertEqual(
            policyCategoryDetail(.send, locale: english), "Sending messages, emails or posts"
        )
        XCTAssertEqual(
            policyCategoryDetail(.delete, locale: turkish), "Dosya, e-posta ya da kayıt silme"
        )
        XCTAssertNil(policyCategoryDetail(.unknown("future_area"), locale: english))
        for id in PolicyCategoryID.catalogOrder {
            XCTAssertNotNil(policyCategoryDetail(id, locale: turkish), "\(id) has no detail")
        }
    }

    // MARK: - Helpers

    /// The rule as `docs/permissions.md` states it, written out so the table
    /// test does not read the code under test.
    private func expectedEffect(
        choice: PolicyChoice, risky: Bool, mode: PolicyMode
    ) -> PolicyEffect {
        switch (choice, mode) {
        case (.allow, _): return .allow
        case (.ask, _): return .ask
        case (.block, _), (.invalid, _): return .block
        case (.inherit, .fullAuto): return .allow
        case (.inherit, .askRisky): return risky ? .ask : .allow
        }
    }

    private func expectedLoosening(
        current: PolicyChoice, updated: PolicyChoice, risky: Bool
    ) -> Bool {
        [PolicyMode.askRisky, .fullAuto].contains { mode in
            let before = expectedEffect(choice: current, risky: risky, mode: mode)
            let after = expectedEffect(choice: updated, risky: risky, mode: mode)
            return after.strictness < before.strictness
        }
    }

    private func makeClient() -> MaxClient {
        PolicyEngine.reset()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PolicyEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    /// The typed failure one refused `PATCH` produces.
    private func policyError(status: Int, body: String) async throws -> PolicyFailure {
        let client = makeClient()
        PolicyEngine.status = status
        PolicyEngine.body = body
        do {
            _ = try await client.setPolicyChoice(.ask, for: .memory, revision: 2, proof: nil)
        } catch let error as MaxClientError {
            guard case .policy(let failure) = error else {
                XCTFail("expected policy, got \(error)")
                throw error
            }
            return failure
        }
        XCTFail("a refusal must throw")
        throw MaxClientError.invalidResponse
    }
}

/// The smallest engine that answers one policy call and records what it got.
private final class PolicyEngine: URLProtocol {
    nonisolated(unsafe) static var status = 200
    nonisolated(unsafe) static var body = "{}"
    nonisolated(unsafe) static var requests: [(method: String, path: String, ifMatch: String?)] = []

    static func reset() {
        status = 200
        body = "{}"
        requests = []
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.requests.append((
            method: request.httpMethod ?? "GET",
            path: request.url?.path ?? "",
            ifMatch: request.value(forHTTPHeaderField: "If-Match")
        ))
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: Self.status,
            httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(Self.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
