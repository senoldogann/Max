import Foundation
import XCTest
@testable import MaxKit

final class PermissionsTests: XCTestCase {
    func testDecodesDeniedGrantAndEmptyAutomationList() throws {
        let wire = #"{"accessibility":"granted","screen_recording":"denied","automation":[]}"#
        let permissions = try JSONDecoder().decode(Permissions.self, from: Data(wire.utf8))
        XCTAssertEqual(permissions.accessibility, .granted)
        XCTAssertEqual(permissions.screenRecording, .denied)
        XCTAssertTrue(permissions.automation.isEmpty)

        let rows = permissionRows(permissions)
        XCTAssertEqual(rows.map(\.title), ["Accessibility", "Screen Recording"])
        XCTAssertEqual(rows.map(\.status.label), ["Granted", "Not granted"])
        XCTAssertEqual(rows.map(\.pane.rawValue), ["Accessibility", "Screen & System Audio Recording"])
        XCTAssertEqual(rows[1].pane.settingsURL?.scheme, "x-apple.systempreferences")
        XCTAssertEqual(rows[1].pane.settingsURL?.query, "Privacy_ScreenCapture")
    }

    func testAutomationTargetUsesTheFixedAutomationPane() throws {
        let wire = """
        {"accessibility":"denied","screen_recording":"granted",
         "automation":[{"bundle_id":"com.example.Fixture","status":"not_asked"}]}
        """
        let permissions = try JSONDecoder().decode(Permissions.self, from: Data(wire.utf8))
        let automation = try XCTUnwrap(permissionRows(permissions).last)
        XCTAssertEqual(automation.title, "Automation: com.example.Fixture")
        XCTAssertEqual(automation.status, .notAsked)
        XCTAssertEqual(automation.pane, .automation)
        XCTAssertEqual(automation.pane.settingsURL?.query, "Privacy_Automation")
    }
}
