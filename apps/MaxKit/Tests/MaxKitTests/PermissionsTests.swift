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
        XCTAssertEqual(
            rows.map(\.title),
            [String(localized: "Accessibility", bundle: .module), String(localized: "Screen Recording", bundle: .module)]
        )
        XCTAssertEqual(
            rows.map(\.status.label),
            [String(localized: "Granted", bundle: .module), String(localized: "Not granted", bundle: .module)]
        )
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
        XCTAssertEqual(
            automation.title,
            String(localized: "Automation: \("com.example.Fixture")", bundle: .module)
        )
        XCTAssertEqual(automation.status, .notAsked)
        XCTAssertEqual(automation.pane, .automation)
        XCTAssertEqual(automation.pane.settingsURL?.query, "Privacy_Automation")
    }

    func testStatusPresentationForEachGrantState() {
        let granted = permissionStatusPresentation(for: .granted)
        XCTAssertEqual(granted.text, String(localized: "Granted", bundle: .module))
        XCTAssertEqual(granted.colorToken, .statusGreen)
        XCTAssertTrue(granted.showsDot)

        let denied = permissionStatusPresentation(for: .denied)
        XCTAssertEqual(denied.text, String(localized: "Not granted", bundle: .module))
        XCTAssertEqual(denied.colorToken, .textSecondary)
        XCTAssertFalse(denied.showsDot)

        let notAsked = permissionStatusPresentation(for: .notAsked)
        XCTAssertEqual(notAsked.text, String(localized: "Unknown", bundle: .module))
        XCTAssertEqual(notAsked.colorToken, .textTertiary)
        XCTAssertFalse(notAsked.showsDot)
    }

    /// The permission rows' English copy, resolved from the catalog in
    /// en_US: the rows above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    /// (The pane raw values stay English by design and need no pin.)
    func testPermissionRowsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Accessibility"), "Accessibility")
        XCTAssertEqual(englishString("Screen Recording"), "Screen Recording")
        XCTAssertEqual(
            englishString("Automation: \("com.example.Fixture")"), "Automation: com.example.Fixture"
        )
        XCTAssertEqual(englishString("Granted"), "Granted")
        XCTAssertEqual(englishString("Not granted"), "Not granted")
        XCTAssertEqual(englishString("Not asked"), "Not asked")
        XCTAssertEqual(englishString("Unknown"), "Unknown")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
