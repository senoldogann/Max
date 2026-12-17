import XCTest
@testable import MaxKitCore

/// A secret-card save starts with the proof when this device has a proof
/// key, so the engine does not answer a wasted bearer-only 403 first.
/// A keyless device has nothing to sign and still tries bearer first.
final class DeviceProofSavingPolicyTests: XCTestCase {
    func testAKeyedSaveStartsWithTheProof() {
        XCTAssertTrue(secretSaveStartsWithProof(hasLocalKey: true))
    }

    func testAKeylessSaveStartsWithABearerRequest() {
        XCTAssertFalse(secretSaveStartsWithProof(hasLocalKey: false))
    }
}
