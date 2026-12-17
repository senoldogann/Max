import Foundation
import XCTest

@testable import MaxKitCore

/// `VersionOut` is decoded by hand, so a field added to the type and its
/// `CodingKeys` but not to `init(from:)` silently reads as nil.
final class VersionOutDecodingTests: XCTestCase {

    /// Found on the owner's iPhone (2026-12-16): the profile's Edit and
    /// rename controls for Identity stayed grey against an engine that
    /// sends `identity_file: true`, because the hand-written decoder
    /// never read the flag and the identity document was never loaded.
    func testEveryOptionalFlagTheEngineSendsIsDecoded() throws {
        let json = #"{"api_version":3,"engine_version":"0.1.0","engine_build":"b1","#
            + #""chat_queue":true,"push_available":true,"push_notifier_running":true,"identity_file":true,"#
            + #""features":["library"],"goal_hierarchy":true,"message_source":true,"#
            + #""schedule_create_id":true}"#
        let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))

        XCTAssertEqual(row.identityFile, true)
        XCTAssertEqual(row.engineBuild, "b1")
        XCTAssertEqual(row.chatQueue, true)
        XCTAssertEqual(row.pushAvailable, true)
        XCTAssertEqual(row.pushNotifierRunning, true)
        XCTAssertEqual(row.features, ["library"])
        XCTAssertEqual(row.goalHierarchy, true)
        XCTAssertEqual(row.messageSource, true)
        XCTAssertEqual(row.scheduleCreateID, true)
    }

    func testInstalledNotifierOverridesTheLegacyConfigurationHint() throws {
        for running in [false, true] {
            let wire = """
                {"api_version":3,"engine_version":"0.1.0",
                 "push_available":\(!running),"push_notifier_running":\(running)}
                """
            let bytes = Data(wire.utf8)
            let current = try JSONDecoder().decode(VersionOut.self, from: bytes)
            XCTAssertEqual(current.effectivePushAvailable, running)
            let old = try JSONDecoder().decode(LegacyPushVersion.self, from: bytes)
            XCTAssertEqual(old.pushAvailable, !running)
        }
    }

    func testNewAppKeepsOlderEnginesTrueFalseAndUnknownAvailability() throws {
        let rows: [(String, Bool?)] = [
            (#","push_available":true"#, true),
            (#","push_available":false"#, false),
            (#","push_available":null"#, nil),
            ("", nil),
            (#","push_available":true,"push_notifier_running":null"#, true),
        ]
        for (ending, expected) in rows {
            let wire = #"{"api_version":3,"engine_version":"0.1.0""# + ending + "}"
            let row = try JSONDecoder().decode(VersionOut.self, from: Data(wire.utf8))
            XCTAssertNil(row.pushNotifierRunning)
            XCTAssertEqual(row.effectivePushAvailable, expected)
        }
    }

    /// Task 838 slice 7a: the new reader against both engines. An engine
    /// before `report_metrics` lists the stable names only, so the app must
    /// not attach `app_metrics` or `timing` events (it would be refused);
    /// the new engine lists the name next to one this build does not know.
    func testReportMetricsIsReadFromTheNewEngineAndAbsentFromTheStableOne() throws {
        let stable = #"{"api_version":3,"engine_version":"0.1.0","features":["library","never_ask"]}"#
        let updated = #"{"api_version":3,"engine_version":"0.2.0","#
            + #""features":["library","never_ask","report_metrics","a_future_feature"]}"#
        let decoder = JSONDecoder()

        let stableRow = try decoder.decode(VersionOut.self, from: Data(stable.utf8))
        let updatedRow = try decoder.decode(VersionOut.self, from: Data(updated.utf8))

        XCTAssertFalse(stableRow.supports(.reportMetrics))
        XCTAssertTrue(stableRow.supports(.neverAsk))
        XCTAssertTrue(updatedRow.supports(.reportMetrics))
        XCTAssertTrue(updatedRow.supports(.neverAsk))
        XCTAssertEqual(EngineFeature.reportMetrics.rawValue, "report_metrics")
    }

    /// The stable reader against the new engine: it reads `features` as plain
    /// names, so the added `report_metrics` entry must not break the handshake.
    func testStableReaderIgnoresTheReportMetricsFeatureName() throws {
        let updated = #"{"api_version":3,"engine_version":"0.2.0","#
            + #""features":["library","report_metrics"]}"#
        let old = try JSONDecoder().decode(LegacyFeaturesVersion.self, from: Data(updated.utf8))
        XCTAssertEqual(old.apiVersion, 3)
        XCTAssertEqual(old.features, ["library", "report_metrics"])
        XCTAssertEqual(old.features.compactMap(LegacyFeature.init(rawValue:)), [.library])
    }

    /// A stable build's feature enum, before `report_metrics` existed.
    private enum LegacyFeature: String {
        case library
        case neverAsk = "never_ask"
    }

    /// The stable Swift reader's handshake: the version and the feature names.
    private struct LegacyFeaturesVersion: Decodable {
        let apiVersion: Int
        let features: [String]

        enum CodingKeys: String, CodingKey {
            case apiVersion = "api_version"
            case features
        }
    }

    /// The stable Swift reader's legacy optional key; unknown fields are ignored.
    private struct LegacyPushVersion: Decodable {
        let pushAvailable: Bool?

        enum CodingKeys: String, CodingKey {
            case pushAvailable = "push_available"
        }
    }
}

/// Old-reader/new-reader check for the `library_thumbnails` feature
/// (task 871): the stable engine's `/v1/version` body has no such name,
/// and the new engine's body lists it beside the names a stable app
/// already knows.
final class LibraryThumbnailsFeatureCompatibilityTests: XCTestCase {

    /// Stable engine answer (before the thumbnail route): the new app must
    /// read the capability as off so the grid never probes the route.
    func testNewReaderTreatsAStableEngineAsWithoutThumbnails() throws {
        let stable = #"{"api_version":3,"engine_version":"0.1.0","#
            + #""features":["attachments","library","schedule_run_now"]}"#
        let row = try JSONDecoder().decode(VersionOut.self, from: Data(stable.utf8))

        XCTAssertFalse(row.supports(.libraryThumbnails))
        XCTAssertTrue(row.supports(.library))
    }

    /// New engine answer read by a stable app: the stable app only holds
    /// the names it knew, so the new name must stay a plain string in the
    /// list and must not hide or break the names beside it.
    func testStableReaderStillReadsTheNamesBesideTheNewFeature() throws {
        let new = #"{"api_version":3,"engine_version":"0.2.0","#
            + #""features":["attachments","library","library_thumbnails","schedule_run_now"]}"#
        let row = try JSONDecoder().decode(VersionOut.self, from: Data(new.utf8))

        XCTAssertEqual(row.features, ["attachments", "library", "library_thumbnails", "schedule_run_now"])
        XCTAssertTrue(row.supports(.library))
        XCTAssertTrue(row.supports(.scheduleRunNow))
        XCTAssertTrue(row.supports(.libraryThumbnails))
        // The wire name is the engine's `VERSION_FEATURES` entry verbatim.
        XCTAssertEqual(EngineFeature.libraryThumbnails.rawValue, "library_thumbnails")
    }
}
