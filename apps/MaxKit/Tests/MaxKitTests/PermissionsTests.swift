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

        let rows = permissionRows(permissions, appNames: [:])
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
        let automation = try XCTUnwrap(permissionRows(permissions, appNames: [:]).last)
        XCTAssertEqual(
            automation.title,
            String(localized: "Automation: \("com.example.Fixture")", bundle: .module)
        )
        XCTAssertEqual(automation.status, .notAsked)
        XCTAssertEqual(automation.pane, .automation)
        XCTAssertEqual(automation.pane.settingsURL?.query, "Privacy_Automation")
    }

    /// An app the Mac knows reads by its name; one that is not installed
    /// keeps its bundle ID, the only name there is for it.
    func testAutomationRowsUseTheAppNameWhenKnown() throws {
        let permissions = Permissions(
            accessibility: .granted, screenRecording: .granted,
            automation: [
                .init(bundleID: "com.apple.Safari", status: .granted),
                .init(bundleID: "com.example.Gone", status: .denied),
            ]
        )
        let rows = permissionRows(permissions, appNames: ["com.apple.Safari": "Safari"])
        XCTAssertEqual(
            rows.suffix(2).map(\.title),
            [
                String(localized: "Automation: \("Safari")", bundle: .module),
                String(localized: "Automation: \("com.example.Gone")", bundle: .module),
            ]
        )
        XCTAssertEqual(rows.suffix(2).map(\.id), ["automation:com.apple.Safari", "automation:com.example.Gone"])
    }

    /// Task 611: Full Disk Access reads Messages. It sits after Screen
    /// Recording and before the Automation rows, opens its own pane, and
    /// shows no row from an engine that does not report it.
    func testFullDiskAccessRowFollowsScreenRecording() throws {
        let wire = """
        {"accessibility":"granted","screen_recording":"granted","full_disk_access":"denied",
         "automation":[{"bundle_id":"com.apple.MobileSMS","status":"granted"}]}
        """
        let permissions = try JSONDecoder().decode(Permissions.self, from: Data(wire.utf8))
        XCTAssertEqual(permissions.fullDiskAccess, .denied)
        let rows = permissionRows(permissions, appNames: ["com.apple.MobileSMS": "Messages"])
        XCTAssertEqual(
            rows.map(\.id),
            ["accessibility", "screen-recording", "full-disk-access", "automation:com.apple.MobileSMS"]
        )
        XCTAssertEqual(rows[2].status, .denied)
        XCTAssertEqual(rows[2].pane, .fullDiskAccess)
        XCTAssertEqual(rows[2].pane.settingsURL?.query, "Privacy_AllFiles")
        XCTAssertEqual(
            permissionDetail(for: .fullDiskAccess),
            String(localized: "Lets Max read your Messages.", bundle: .module)
        )

        let older = #"{"accessibility":"granted","screen_recording":"granted","automation":[]}"#
        let old = try JSONDecoder().decode(Permissions.self, from: Data(older.utf8))
        XCTAssertNil(old.fullDiskAccess)
        XCTAssertFalse(permissionRows(old, appNames: [:]).contains { $0.pane == .fullDiskAccess })
    }

    /// Task 440: Calendar and Reminders decode, sit before Automation,
    /// open their own panes, and show no row from an older engine.
    func testCalendarAndRemindersRows() throws {
        let wire = """
        {"accessibility":"granted","screen_recording":"granted","calendar":"not_asked",
         "reminders":"denied","automation":[]}
        """
        let permissions = try JSONDecoder().decode(Permissions.self, from: Data(wire.utf8))
        XCTAssertEqual(permissions.calendar, .notAsked)
        XCTAssertEqual(permissions.reminders, .denied)
        let rows = permissionRows(permissions, appNames: [:])
        XCTAssertEqual(rows.map(\.id), ["accessibility", "screen-recording", "calendar", "reminders"])
        XCTAssertEqual(rows[2].pane.settingsURL?.query, "Privacy_Calendars")
        XCTAssertEqual(rows[3].pane.settingsURL?.query, "Privacy_Reminders")
        XCTAssertEqual(PermissionRequestKind(pane: .calendar), .calendar)
        XCTAssertEqual(PermissionRequestKind(pane: .reminders), .reminders)
        XCTAssertNil(PermissionRequestKind(pane: .accessibility))

        let older = #"{"accessibility":"granted","screen_recording":"granted","automation":[]}"#
        let old = try JSONDecoder().decode(Permissions.self, from: Data(older.utf8))
        XCTAssertNil(old.calendar)
        XCTAssertNil(old.reminders)
    }

    /// The color sits in the dot; the words are the same everywhere.
    func testStatusPresentationForEachGrantState() {
        let granted = permissionStatusPresentation(for: .granted)
        XCTAssertEqual(granted.text, String(localized: "Granted", bundle: .module))
        XCTAssertEqual(granted.dot, .statusGreen)

        let denied = permissionStatusPresentation(for: .denied)
        XCTAssertEqual(denied.text, String(localized: "Not granted", bundle: .module))
        XCTAssertEqual(denied.dot, .destructive)

        let notAsked = permissionStatusPresentation(for: .notAsked)
        XCTAssertEqual(notAsked.text, String(localized: "Not asked", bundle: .module))
        XCTAssertNil(notAsked.dot)
    }

    func testEveryGrantSaysWhatItLetsMaxDo() {
        XCTAssertEqual(
            permissionDetail(for: .screenRecording),
            String(localized: "Lets Max see the screen for desktop work.", bundle: .module)
        )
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
        XCTAssertEqual(englishString("Full Disk Access"), "Full Disk Access")
        XCTAssertEqual(englishString("Lets Max read your Messages."), "Lets Max read your Messages.")
        XCTAssertEqual(englishString("Calendar"), "Calendar")
        XCTAssertEqual(englishString("Calendars"), "Calendars")
        XCTAssertEqual(englishString("Reminders"), "Reminders")
        XCTAssertEqual(englishString("Lets Max read your calendar."), "Lets Max read your calendar.")
        XCTAssertEqual(englishString("Lets Max read your reminders."), "Lets Max read your reminders.")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
