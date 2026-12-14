import Foundation
import XCTest
@testable import MaxKit

/// The Claude settings the Mac's settings pane reads and saves.
final class EngineSettingsTests: XCTestCase {

    func testTheEngineSettingsReadTheModelAndEffort() throws {
        let json = Data(
            #"""
            {"values":{"provider":"claude-subscription","claude_model":"haiku","claude_effort":"high"},
             "sources":{},"file_problem":null}
            """#.utf8
        )
        let out = try JSONDecoder().decode(EngineSettingsOut.self, from: json)
        XCTAssertEqual(out.settings, EngineSettings(claudeModel: "haiku", claudeEffort: .high))
    }

    /// An engine older than the model setting answers neither key, and the
    /// pane still reads: no model means the CLI's own choice.
    func testAnEngineWithoutTheKeysReadsAsTheCliDefault() throws {
        let json = Data(#"{"values":{"provider":"claude-subscription"}}"#.utf8)
        let out = try JSONDecoder().decode(EngineSettingsOut.self, from: json)
        XCTAssertEqual(out.settings, EngineSettings(claudeModel: "", claudeEffort: .default))
    }

    func testOnlyAnEngineAdvertisingTheFeatureOffersClaudeWrites() throws {
        let old = Data(#"{"api_version":3,"engine_version":"1.0"}"#.utf8)
        let updated = Data(
            #"{"api_version":3,"engine_version":"1.0","features":["claude_model_choice"]}"#.utf8
        )
        let decoder = JSONDecoder()
        XCTAssertFalse(try decoder.decode(VersionOut.self, from: old).supports(.claudeModelChoice))
        XCTAssertTrue(try decoder.decode(VersionOut.self, from: updated).supports(.claudeModelChoice))
    }

    func testAnUnknownEffortKeepsItsWireValue() {
        let level = ClaudeEffort(rawValue: "max")
        XCTAssertTrue(level.isUnknown)
        XCTAssertEqual(level.rawValue, "max")
    }

    func testTheLevelsThePaneOffersAreTheFourTheEngineKnows() {
        XCTAssertEqual(
            ClaudeEffort.offered.map(\.rawValue), ["default", "low", "medium", "high"]
        )
    }

    func testSavingSendsOnlyTheTwoKeysThePaneEdits() throws {
        let body = EngineSettingsBody(claudeModel: "opus", claudeEffort: "low")
        let encoded = try JSONEncoder().encode(body)
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: encoded) as? [String: String]
        )
        XCTAssertEqual(object, ["claude_model": "opus", "claude_effort": "low"])
    }
}
