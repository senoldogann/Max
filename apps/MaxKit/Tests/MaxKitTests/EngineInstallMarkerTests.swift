import XCTest
@testable import MaxKit

final class EngineInstallMarkerTests: XCTestCase {
    private let marker = EngineInstallMarker(build: "new", databaseVersion: 15)

    func testNothingInterruptedMeansNothingToDo() {
        let plan = engineResumePlan(markerPresent: false, marker: nil, installedBuild: "old", treePending: false)
        XCTAssertEqual(plan, EngineResumePlan(verify: false, markerApplies: false, discardMarker: false))
    }

    func testAKilledInstallAfterTheSwitchIsVerifiedWithItsMarker() {
        let plan = engineResumePlan(markerPresent: true, marker: marker, installedBuild: "new", treePending: true)
        XCTAssertEqual(plan, EngineResumePlan(verify: true, markerApplies: true, discardMarker: false))
    }

    func testAKilledInstallBeforeTheSwitchOnlyDropsTheMarker() {
        let plan = engineResumePlan(markerPresent: true, marker: marker, installedBuild: "old", treePending: false)
        XCTAssertEqual(plan, EngineResumePlan(verify: false, markerApplies: false, discardMarker: true))
    }

    func testAMarkerThatOutlivedItsVerdictIsStale() {
        // Verified, but removing the marker failed: the tree is settled on its build.
        let settled = engineResumePlan(markerPresent: true, marker: marker, installedBuild: "new", treePending: false)
        XCTAssertEqual(settled, EngineResumePlan(verify: false, markerApplies: false, discardMarker: true))
    }

    func testAPendingTreeFromAnOlderAppIsStillVerifiedWithoutAMarker() {
        let plan = engineResumePlan(markerPresent: false, marker: nil, installedBuild: "new", treePending: true)
        XCTAssertEqual(plan, EngineResumePlan(verify: true, markerApplies: false, discardMarker: false))
    }

    func testAMarkerForAnotherBuildOrUnreadableIsDiscardedButThePendingTreeIsVerified() {
        let other = engineResumePlan(markerPresent: true, marker: marker, installedBuild: "else", treePending: true)
        XCTAssertEqual(other, EngineResumePlan(verify: true, markerApplies: false, discardMarker: true))
        let unreadable = engineResumePlan(markerPresent: true, marker: nil, installedBuild: "new", treePending: true)
        XCTAssertEqual(unreadable, EngineResumePlan(verify: true, markerApplies: false, discardMarker: true))
    }

    #if os(macOS)
    func testTheMarkerAndRefusalReceiptLiveInTheDataDirectory() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let layout = EngineInstallLayout(root: root)
        XCTAssertNil(layout.installMarker)
        XCTAssertFalse(layout.hasInstallMarker)

        try layout.writeInstallMarker(marker)
        XCTAssertEqual(EngineInstallLayout(root: root).installMarker, marker)
        try layout.writeInstallMarker(EngineInstallMarker(build: "first", databaseVersion: nil))
        XCTAssertEqual(layout.installMarker, EngineInstallMarker(build: "first", databaseVersion: nil))
        try layout.clearInstallMarker()
        try layout.clearInstallMarker()
        XCTAssertFalse(layout.hasInstallMarker)

        try Data("not json".utf8).write(to: layout.installMarkerURL)
        XCTAssertTrue(layout.hasInstallMarker)
        XCTAssertNil(layout.installMarker)

        try layout.recordSchemaRefusal(EngineSchemaRefusal(build: "debug", schema: 14))
        XCTAssertEqual(layout.schemaRefusal, EngineSchemaRefusal(build: "debug", schema: 14))
        try layout.clearSchemaRefusal()
        try layout.clearSchemaRefusal()
        XCTAssertNil(layout.schemaRefusal)
    }
    #endif
}
