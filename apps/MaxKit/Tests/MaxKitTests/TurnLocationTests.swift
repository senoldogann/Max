import Foundation
import XCTest
@testable import MaxKit

/// Task 460: the phone's approximate location on one owner turn.
final class TurnLocationTests: XCTestCase {

    func testLocationRoundsToTwoDecimalsAndWholeMetres() {
        let location = TurnLocation(
            latitude: 65.012345, longitude: 25.471987, accuracyM: 812.4
        )
        XCTAssertEqual(location.latitude, 65.01, accuracy: 0.0001)
        XCTAssertEqual(location.longitude, 25.47, accuracy: 0.0001)
        XCTAssertEqual(location.accuracyM, 812)
        XCTAssertEqual(location.chipText, "65.01, 25.47")
    }

    func testLocationEncodesWithTheEngineKeys() throws {
        let data = try JSONEncoder().encode(
            TurnLocation(latitude: 65.01, longitude: 25.47, accuracyM: 812)
        )
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: data) as? [String: Any]
        )
        XCTAssertEqual(Set(object.keys), ["latitude", "longitude", "accuracy_m"])
    }

    func testMessageDecodesWithAndWithoutLocation() throws {
        let base = """
            {"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conversation_id":"c","role":"user",
             "text":"Hi","created_at":"2026-12-15T07:00:00Z","failure":null
            """
        let plain = try JSONDecoder().decode(MessageOut.self, from: Data((base + "}").utf8))
        XCTAssertNil(plain.location)
        let located = try JSONDecoder().decode(
            MessageOut.self,
            from: Data((base + ",\"location\":{\"latitude\":65.01,\"longitude\":25.47}}").utf8)
        )
        XCTAssertEqual(located.location?.chipText, "65.01, 25.47")
        XCTAssertNil(located.location?.accuracyM)
    }

    func testSettingDefaultsOffInTheModel() {
        XCTAssertFalse(TurnLocationSetting(enabled: false).enabled)
    }
}
