import XCTest
@testable import MaxKit

/// Which side a mismatch names, so a screen's title and its sentence agree.
final class UpdateSideTests: XCTestCase {

    private func server(_ apiVersion: Int) -> VersionOut {
        VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0")
    }

    private func side(engine: Int, app: Int) -> UpdateSide? {
        updateSide(compatibility(server: server(engine), client: ClientVersion(apiVersion: app)))
    }

    func testMatchingVersionsNameNoSide() {
        XCTAssertNil(side(engine: 1, app: 1))
    }

    func testAnEngineAheadOfTheAppNamesThisApp() {
        XCTAssertEqual(side(engine: 2, app: 1), .app)
    }

    func testAnEngineBehindTheAppNamesMaxOnTheMac() {
        XCTAssertEqual(side(engine: 1, app: 2), .mac)
    }

    func testTheShippedVersionsAgreeWithTheEngine() {
        XCTAssertNil(side(engine: ClientVersion.current.apiVersion, app: ClientVersion.current.apiVersion))
    }
}
