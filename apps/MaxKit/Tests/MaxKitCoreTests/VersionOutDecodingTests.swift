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
            + #""chat_queue":true,"push_available":true,"identity_file":true,"#
            + #""features":["library"],"goal_hierarchy":true,"message_source":true,"#
            + #""schedule_create_id":true}"#
        let row = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))

        XCTAssertEqual(row.identityFile, true)
        XCTAssertEqual(row.engineBuild, "b1")
        XCTAssertEqual(row.chatQueue, true)
        XCTAssertEqual(row.pushAvailable, true)
        XCTAssertEqual(row.features, ["library"])
        XCTAssertEqual(row.goalHierarchy, true)
        XCTAssertEqual(row.messageSource, true)
        XCTAssertEqual(row.scheduleCreateID, true)
    }
}
