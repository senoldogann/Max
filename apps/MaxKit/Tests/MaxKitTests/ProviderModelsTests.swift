import Foundation
import XCTest
@testable import MaxKit

/// Task 629: the provider model list the Claude picker reads, its capability
/// gate and the 502 reason the pane shows with Try again.
final class ProviderModelsTests: XCTestCase {

    func testTheRouteDecodesModelsWithEffortsAndHints() throws {
        let json = Data(
            #"[{"id":"opus","display_name":"Opus","efforts":["default","high","xhigh"],"hint":"strongest"}]"#.utf8
        )
        let model = try XCTUnwrap(JSONDecoder().decode([ProviderModel].self, from: json).first)
        XCTAssertEqual(model.id, "opus")
        XCTAssertEqual(model.displayName, "Opus")
        XCTAssertEqual(model.hint, "strongest")
        XCTAssertEqual(model.efforts.map(\.rawValue), ["default", "high", "xhigh"])
        XCTAssertTrue(model.efforts[2].isUnknown)
        XCTAssertTrue(ClaudeModelChoice.label(model).hasPrefix("Opus — "))
    }

    func testThePickerFiltersEffortsAndKeepsAnAllowedOne() {
        let model = ProviderModel(
            id: "haiku", displayName: "Haiku", efforts: [.default, .low], hint: "fastest"
        )
        XCTAssertEqual(
            ClaudeModelChoice.efforts(for: "haiku", in: [model]).map(\.rawValue),
            ["default", "low"]
        )
        XCTAssertEqual(ClaudeModelChoice.efforts(for: "", in: [model]), ClaudeEffort.offered)
        XCTAssertEqual(ClaudeModelChoice.efforts(for: "saved", in: [model]), ClaudeEffort.offered)
        XCTAssertEqual(ClaudeModelChoice.effort(.high, allowedBy: [.default, .low]), .default)
        XCTAssertEqual(ClaudeModelChoice.effort(.low, allowedBy: [.default, .low]), .low)
    }

    func testProviderModelsIsBehindTheCapability() throws {
        let decoder = JSONDecoder()
        let old = try decoder.decode(
            VersionOut.self, from: Data(#"{"api_version":3,"engine_version":"1.0"}"#.utf8)
        )
        let updated = try decoder.decode(
            VersionOut.self,
            from: Data(#"{"api_version":3,"engine_version":"1.0","features":["provider_models"]}"#.utf8)
        )
        XCTAssertFalse(old.supports(.providerModels))
        XCTAssertTrue(updated.supports(.providerModels))
    }

    func testA502ShowsTheEnginesReasonAndAMalformedOneFallsBack() {
        let reason = "opencode-go could not list its models: ConnectError"
        let error = MaxClientError.http(statusCode: 502, body: #"{"detail":"\#(reason)"}"#)
        XCTAssertEqual(providerModelsErrorText(for: error), reason)
        let malformed = MaxClientError.http(statusCode: 502, body: "nope")
        XCTAssertEqual(
            providerModelsErrorText(for: malformed), ownerFacingErrorText(for: malformed)
        )
        XCTAssertEqual(ClaudeModelChoice.hintText("new-hint"), "new-hint")
    }
}
