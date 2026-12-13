import Foundation
import XCTest
@testable import MaxKit

/// The rules behind Settings → Engine: how `GET /v1/settings` decodes, which
/// values may be sent, which keys a save carries and how a refusal reads.
final class EngineSettingsTests: XCTestCase {

    // MARK: - Decoding

    func testSnapshotDecodesTextNumberAndNull() throws {
        let json = """
            {"values":{"provider":"opencode-go","tailnet_port":9000,"public_url":null,\
            "apns_key_id":"…ABCD"},\
            "sources":{"provider":"env","tailnet_port":"file","public_url":"default"},\
            "file_problem":{"path":"/tmp/settings.json","setting":"tailnet_port","reason":"bad"}}
            """
        let snapshot = try JSONDecoder().decode(EngineSettingsSnapshot.self, from: Data(json.utf8))

        XCTAssertEqual(snapshot.text(.provider), "opencode-go")
        XCTAssertEqual(snapshot.integer(.tailnetPort), 9000)
        XCTAssertEqual(snapshot.text(.publicURL), "")
        XCTAssertEqual(snapshot.source(.provider), .environment)
        XCTAssertEqual(snapshot.source(.tailnetPort), .file)
        XCTAssertEqual(snapshot.source(.publicURL), .fallback)
        XCTAssertEqual(snapshot.fileProblem?.setting, "tailnet_port")
    }

    // MARK: - Port rules

    func testThePortRulesMirrorTheEngine() {
        let cases: [(String, [EngineSettingsDraftProblem])] = [
            ("8771", []),
            ("1", []),
            ("65535", []),
            ("443", [.portReserved(443)]),
            ("10000", [.portReserved(10000)]),
            ("8770", [.portReserved(8770)]),
            ("0", [.portOutOfRange(0)]),
            ("65536", [.portOutOfRange(65536)]),
            ("-5", [.portOutOfRange(-5)]),
            ("", [.portMissing]),
            ("  ", [.portMissing]),
            ("80a", [.portNotANumber]),
        ]
        for (text, expected) in cases {
            let draft = EngineSettingsDraft(
                provider: .claudeSubscription, opencodeModel: "", publicURL: "",
                tailnetPortText: text
            )
            XCTAssertEqual(draft.problems, expected, "port \"\(text)\"")
            XCTAssertEqual(draft.isValid, expected.isEmpty, "port \"\(text)\"")
        }
    }

    func testThePublicAddressMustBeAnHTTPSTailnetName() {
        func problems(_ address: String) -> [EngineSettingsDraftProblem] {
            EngineSettingsDraft(
                provider: .claudeSubscription, opencodeModel: "", publicURL: address,
                tailnetPortText: "8771"
            ).problems
        }
        XCTAssertEqual(problems(""), [])
        XCTAssertEqual(problems("https://mac.tail1234.ts.net"), [])
        XCTAssertEqual(problems("https://mac.tail1234.ts.net:8771"), [])
        XCTAssertEqual(problems("http://mac.tail1234.ts.net"), [.publicURLNotTailnet])
        XCTAssertEqual(problems("https://example.com"), [.publicURLNotTailnet])
        XCTAssertEqual(problems("mac.tail1234.ts.net"), [.publicURLNotTailnet])
    }

    // MARK: - What a save sends

    private static let running = EngineSettingsSnapshot(
        values: [
            "provider": .text("claude-subscription"),
            "opencode_go_model": .text(""),
            "public_url": .text("https://mac.tail1234.ts.net"),
            "tailnet_port": .number(8771),
        ]
    )

    func testAnUntouchedDraftSendsNothing() {
        let draft = EngineSettingsDraft(snapshot: Self.running)
        XCTAssertNil(draft.request(comparedTo: Self.running, restartNow: false))
    }

    func testOnlyTheChangedKeysAreSent() throws {
        var draft = EngineSettingsDraft(snapshot: Self.running)
        draft.tailnetPortText = "9001"
        let request = try XCTUnwrap(draft.request(comparedTo: Self.running, restartNow: false))

        XCTAssertEqual(request, EngineSettingsRequest(tailnetPort: 9001))
        let body = try JSONEncoder().encode(request)
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(Set(object.keys), ["tailnet_port", "restart_now"])
    }

    func testClearingThePublicAddressSendsAnEmptyString() throws {
        var draft = EngineSettingsDraft(snapshot: Self.running)
        draft.publicURL = "  "
        let request = try XCTUnwrap(draft.request(comparedTo: Self.running, restartNow: false))
        XCTAssertEqual(request.publicURL, "")
    }

    func testTheModelIsOnlySentForOpenCodeGo() throws {
        var draft = EngineSettingsDraft(snapshot: Self.running)
        draft.opencodeModel = "glm-x"
        XCTAssertNil(draft.request(comparedTo: Self.running, restartNow: false))

        draft.provider = .opencodeGo
        let request = try XCTUnwrap(draft.request(comparedTo: Self.running, restartNow: false))
        XCTAssertEqual(request.provider, "opencode-go")
        XCTAssertEqual(request.opencodeGoModel, "glm-x")
    }

    func testAnInvalidDraftSendsNothing() {
        var draft = EngineSettingsDraft(snapshot: Self.running)
        draft.tailnetPortText = "443"
        XCTAssertNil(draft.request(comparedTo: Self.running, restartNow: false))
    }

    func testStoppingARunIsCarriedInTheBody() throws {
        var draft = EngineSettingsDraft(snapshot: Self.running)
        draft.tailnetPortText = "9001"
        let request = try XCTUnwrap(draft.request(comparedTo: Self.running, restartNow: true))
        XCTAssertTrue(request.restartNow)
    }

    // MARK: - Refusals

    func testARunningTaskAsksFirst() {
        let error = MaxClientError.http(statusCode: 409, body: #"{"detail":"A run is active."}"#)
        XCTAssertEqual(engineSettingsFailure(error), .runActive)
    }

    func testEveryRefusedValueNamesItself() {
        let body = """
            {"detail":{"problems":[{"setting":"tailnet_port","reason":"must be 1-65535"},\
            {"setting":"public_url","reason":"too long"}]}}
            """
        let failure = engineSettingsFailure(MaxClientError.http(statusCode: 422, body: body))
        XCTAssertEqual(
            failure,
            .rejected([
                EngineSettingsRejection(setting: "tailnet_port", reason: "must be 1-65535"),
                EngineSettingsRejection(setting: "public_url", reason: "too long"),
            ])
        )
    }

    func testAnUnreadableRefusalFallsToTheGeneralText() {
        let failure = engineSettingsFailure(MaxClientError.http(statusCode: 422, body: "nope"))
        guard case .other = failure else {
            return XCTFail("expected .other, got \(failure)")
        }
    }
}
