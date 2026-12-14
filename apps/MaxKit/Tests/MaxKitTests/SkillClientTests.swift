import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import XCTest
@testable import MaxKit

final class SkillClientTests: XCTestCase, @unchecked Sendable {
    func testOnlyExactSkillsFeatureEnablesPilot() throws {
        for (fields, expected) in [
            ("", false),
            (#","features":null"#, false),
            (#","features":[]"#, false),
            (#","features":["Skills","skills-v2","not-skills"]"#, false),
            (#","features":["future","skills"]"#, true),
        ] {
            let data = Data((#"{"api_version":3,"engine_version":"test""# + fields + "}").utf8)
            let version = try JSONDecoder().decode(VersionOut.self, from: data)
            XCTAssertEqual(version.supportsSkills, expected)
        }
    }

    func testCatalogDetailEditAndRevisionGuardedDelete() async throws {
        let client = makeClient()
        let catalog = try await client.listSkills()
        XCTAssertEqual(catalog, [
            SkillSummary(id: SkillFixture.skillID, slug: "take-notes", revision: 1, title: "Take notes")
        ])
        let detail = try await client.skill(id: "82234567-89AB-4CDE-8F01-23456789ABCD")
        XCTAssertEqual(detail.instructions, "One line\nAnother line")
        let updated = try await client.editSkill(
            id: SkillFixture.skillID, revision: 1, title: "Revised", instructions: "New\nbody"
        )
        XCTAssertEqual(updated.revision, 2)
        XCTAssertEqual(updated.title, "Revised")
        try await client.deleteSkill(id: SkillFixture.skillID, revision: 2)
    }

    func testProposalDecisionEchoesDigestAndKeepsNullableFields() async throws {
        let client = makeClient()
        let proposal = try await client.skillProposal(id: SkillFixture.proposalID)
        XCTAssertEqual(proposal.status, "pending")
        XCTAssertEqual(proposal.instructions, "One line\nAnother line")
        XCTAssertNil(proposal.skillID)
        let declined = try await client.decideSkillProposal(
            id: proposal.id, digest: proposal.digest, decision: .decline
        )
        XCTAssertEqual(declined.status, "declined")
        XCTAssertNil(declined.instructions)
        let approved = try await client.decideSkillProposal(
            id: proposal.id, digest: proposal.digest, decision: .approve
        )
        XCTAssertEqual(approved.skillID, SkillFixture.skillID)
    }

    func testInvocationHasSeparateRouteAndNeverDowngradesAfterEngineRefusal() async throws {
        let client = makeClient()
        let messageID = try XCTUnwrap(UUID(uuidString: "01234567-89ab-4cde-8f01-23456789abcd"))
        let response = try await client.invokeSkill(
            conversationID: SkillFixture.conversationID, messageID: messageID,
            skillID: SkillFixture.skillID, revision: 1, text: "Owner words"
        )
        XCTAssertEqual(response.runID, "run-retained")
        XCTAssertEqual(response.runState, .queued)
        do {
            _ = try await client.invokeSkill(
                conversationID: SkillFixture.conversationID, messageID: messageID,
                skillID: SkillFixture.skillID, revision: 2, text: "Owner words"
            )
            XCTFail("An older engine must not receive the invocation as an ordinary message")
        } catch {
            guard let error = error as? MaxClientError, case .http(statusCode: 404, body: _) = error else {
                return XCTFail("Expected the old-engine route refusal")
            }
        }
    }

    func testExplicitSlashProseDoesNotUseLegacyMessageRoute() async throws {
        let client = makeClient()
        let messageID = try XCTUnwrap(UUID(uuidString: SkillFixture.messageID))
        let accepted = try await client.sendLiteralSkillText(
            conversationID: SkillFixture.conversationID, messageID: messageID, text: "/some prose"
        )
        XCTAssertEqual(accepted.runID, "literal-retained")
        do {
            _ = try await client.sendLiteralSkillText(
                conversationID: SkillFixture.conversationID, messageID: messageID, text: "/older engine"
            )
            XCTFail("An older engine must not receive the raw slash bytes on a legacy route")
        } catch {
            guard let error = error as? MaxClientError, case .http(statusCode: 404, body: _) = error else {
                return XCTFail("Expected the old-engine route refusal")
            }
        }
    }

    func testUnsafeIDsFailBeforeSendingAndConflictUsesKnownCode() async throws {
        let client = makeClient()
        for id in ["../version", "%2F", SkillFixture.skillID + "?revision=4"] {
            do {
                _ = try await client.skill(id: id)
                XCTFail("Unsafe ID must not leave the client")
            } catch {
                XCTAssertEqual(SkillFailure.reason(for: error), .invalidID)
            }
        }
        do {
            try await client.deleteSkill(id: SkillFixture.skillID, revision: 1)
            XCTFail("Stale revision must not delete")
        } catch {
            XCTAssertEqual(SkillFailure.reason(for: error), .changed)
        }
    }

    func testDiagnosticsRedactAllSkillIdentifiersAndQueryValues() {
        let id = SkillFixture.skillID
        XCTAssertEqual(reportRouteTemplate(path: "v1/skills/\(id)?revision=7"), "v1/skills/{id}")
        XCTAssertEqual(
            reportRouteTemplate(path: "v1/skill-proposals/\(id)/decision"),
            "v1/skill-proposals/{id}/decision"
        )
        XCTAssertEqual(
            reportRouteTemplate(path: "v1/conversations/\(id)/skill-invocations/\(id)"),
            "v1/conversations/{id}/skill-invocations/{id}"
        )
        XCTAssertEqual(
            reportRouteTemplate(path: "v1/conversations/\(id)/literal-messages/\(id)"),
            "v1/conversations/{id}/literal-messages/{id}"
        )
    }

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [SkillFixture.self]
        return MaxClient(
            baseURL: URL(string: "https://maxd.test")!, deviceToken: "fixture-device",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 32)
        )
    }
}

private final class SkillFixture: URLProtocol {
    static let skillID = "8223456789ab4cde8f0123456789abcd"
    static let proposalID = "a123456789ab4cde8f0123456789abcd"
    static let conversationID = "f123456789ab4cde8f0123456789abcd"
    static let messageID = "01234567-89ab-4cde-8f01-23456789abcd"
    static let digest = String(repeating: "a", count: 64)
    static let summary = """
        {"id":"\(skillID)","slug":"take-notes","title":"Take notes","revision":1}
        """

    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer fixture-device")
        XCTAssertEqual(
            request.value(forHTTPHeaderField: ClientVersion.apiHeaderField),
            ClientVersion.current.apiHeaderValue
        )
        let (status, body) = fixture(path: url.path, method: request.httpMethod ?? "", query: url.query)
        let response = HTTPURLResponse(
            url: url, statusCode: status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        if !body.isEmpty {
            client?.urlProtocol(self, didLoad: Data(body.utf8))
        }
        client?.urlProtocolDidFinishLoading(self)
    }

    private func fixture(path: String, method: String, query: String?) -> (Int, String) {
        switch (method, path) {
        case ("GET", "/v1/skills"):
            return (200, "[\(Self.summary)]")
        case ("GET", "/v1/skills/\(Self.skillID)"):
            return (200, String(Self.summary.dropLast()) + #","instructions":"One line\nAnother line"}"#)
        case ("PATCH", "/v1/skills/\(Self.skillID)"):
            assertBody(["revision": 1, "title": "Revised", "instructions": "New\nbody"])
            return (200, """
                {"id":"\(Self.skillID)","slug":"take-notes","title":"Revised","revision":2,
                "instructions":"New\\nbody"}
                """)
        case ("DELETE", "/v1/skills/\(Self.skillID)"):
            XCTAssertNil(request.httpBody)
            if query == "revision=1" {
                return (409, #"{"detail":{"code":"skill_changed"}}"#)
            }
            XCTAssertEqual(query, "revision=2")
            return (204, "")
        case ("GET", "/v1/skill-proposals/\(Self.proposalID)"):
            return (200, proposal(status: "pending", showContent: true))
        case ("PUT", "/v1/skill-proposals/\(Self.proposalID)/decision"):
            let body = bodyObject()
            let approve = body["decision"] as? String == "approve"
            assertBody(["digest": Self.digest, "decision": approve ? "approve" : "decline"], actual: body)
            return (200, proposal(status: approve ? "approved" : "declined", showContent: approve))
        case ("PUT", "/v1/conversations/\(Self.conversationID)/literal-messages/\(Self.messageID)"):
            let body = bodyObject()
            if body["text"] as? String == "/older engine" {
                assertBody(["text": "/older engine"], actual: body)
                return (404, #"{"detail":"Not Found"}"#)
            }
            assertBody(["text": "/some prose"], actual: body)
            return (201, #"{"run_id":"literal-retained","run_state":"queued"}"#)
        case ("PUT", "/v1/conversations/\(Self.conversationID)/skill-invocations/\(Self.messageID)"):
            let body = bodyObject()
            let revision = body["revision"] as? Int
            assertBody(["skill_id": Self.skillID, "revision": revision ?? 0, "text": "Owner words"], actual: body)
            if revision == 2 { return (404, #"{"detail":"Not Found"}"#) }
            XCTAssertEqual(revision, 1)
            return (201, #"{"run_id":"run-retained","run_state":"queued"}"#)
        default:
            XCTFail("Unexpected request: \(method) \(path)")
            return (500, "{}")
        }
    }

    private func proposal(status: String, showContent: Bool) -> String {
        let skill = status == "approved" ? "\"\(Self.skillID)\"" : "null"
        let content = showContent
            ? #""slug":"take-notes","title":"Take notes","instructions":"One line\nAnother line""#
            : #""slug":null,"title":null,"instructions":null"#
        return """
            {"id":"\(Self.proposalID)","digest":"\(Self.digest)","status":"\(status)",
            "skill_id":\(skill),\(content)}
            """
    }

    private func bodyObject() -> [String: AnyHashable] {
        let data = request.httpBody ?? readBodyStream()
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: AnyHashable] ?? [:]
    }

    private func readBodyStream() -> Data {
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var bytes = [UInt8](repeating: 0, count: 512)
        while true {
            let count = stream.read(&bytes, maxLength: 512)
            guard count > 0 else { return data }
            data.append(contentsOf: bytes.prefix(count))
        }
    }

    private func assertBody(_ expected: [String: AnyHashable], actual: [String: AnyHashable]? = nil) {
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
        // Foundation's NSNumber and Swift Int may compare differently as
        // AnyHashable on Linux; the JSON wire value must be identical.
        do {
            let actualJSON = try JSONSerialization.data(
                withJSONObject: (actual ?? bodyObject()).mapValues { $0.base }, options: [.sortedKeys]
            )
            let expectedJSON = try JSONSerialization.data(
                withJSONObject: expected.mapValues { $0.base }, options: [.sortedKeys]
            )
            XCTAssertEqual(actualJSON, expectedJSON)
        } catch {
            XCTFail("Could not compare fixture JSON: \(error)")
        }
    }
}
