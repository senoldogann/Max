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
            [String(localized: "Accessibility", table: "Permissions", bundle: .module), String(localized: "Screen Recording", table: "Permissions", bundle: .module)]
        )
        XCTAssertEqual(
            rows.map(\.status.label),
            [String(localized: "Granted", table: "Permissions", bundle: .module), String(localized: "Not granted", table: "Permissions", bundle: .module)]
        )
        XCTAssertEqual(rows.map(\.pane.rawValue), ["Accessibility", "Screen & System Audio Recording"])
        XCTAssertEqual(rows[1].pane.settingsURL?.scheme, "x-apple.systempreferences")
        XCTAssertEqual(rows[1].pane.settingsURL?.query, "Privacy_ScreenCapture")
    }

    func testContactsRowIsAdditiveAndOptionalForOnboarding() throws {
        let wire = #"{"accessibility":"granted","screen_recording":"granted","automation":[],"contacts":"limited"}"#
        let permissions = try JSONDecoder().decode(Permissions.self, from: Data(wire.utf8))
        let contacts = try XCTUnwrap(permissionRows(permissions, appNames: [:]).last)
        XCTAssertEqual(contacts.id, "contacts")
        XCTAssertEqual(contacts.status, .limited)
        XCTAssertEqual(contacts.pane.settingsURL?.query, "Privacy_Contacts")
        let steps = onboardingSteps(permissions: permissions, appNames: [:])
        XCTAssertTrue(onboardingIsComplete(steps))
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
            String(localized: "Automation: \("com.example.Fixture")", table: "Permissions", bundle: .module)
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
            ],
            escStop: nil
        )
        let rows = permissionRows(permissions, appNames: ["com.apple.Safari": "Safari"])
        XCTAssertEqual(
            rows.suffix(2).map(\.title),
            [
                String(localized: "Automation: \("Safari")", table: "Permissions", bundle: .module),
                String(localized: "Automation: \("com.example.Gone")", table: "Permissions", bundle: .module),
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
            String(localized: "Lets Max read your Messages.", table: "Permissions", bundle: .module)
        )

        let older = #"{"accessibility":"granted","screen_recording":"granted","automation":[]}"#
        let old = try JSONDecoder().decode(Permissions.self, from: Data(older.utf8))
        XCTAssertNil(old.fullDiskAccess)
        XCTAssertFalse(permissionRows(old, appNames: [:]).contains { $0.pane == .fullDiskAccess })
    }

    /// Task 695: the Esc-stop row follows Full Disk Access, maps each
    /// readiness onto the grant row, and only `needs_input_monitoring`
    /// offers the Input Monitoring pane. Absent hides the row.
    func testEscStopRowForEachReadiness() throws {
        func row(_ escStop: EscapeStopReadiness?) throws -> PermissionRow? {
            permissionRows(
                Permissions(
                    accessibility: .granted, screenRecording: .granted, automation: [],
                    fullDiskAccess: .granted, escStop: escStop
                ),
                appNames: [:]
            ).first { $0.id == "esc-stop" }
        }
        XCTAssertNil(try row(nil))

        let ready = try XCTUnwrap(row(.ready))
        XCTAssertEqual(ready.status, .granted)
        XCTAssertEqual(ready.pane, .inputMonitoring)
        XCTAssertFalse(ready.showsSettingsButton)
        XCTAssertEqual(ready.detail, permissionDetail(for: .inputMonitoring))

        let needs = try XCTUnwrap(row(.needsInputMonitoring))
        XCTAssertEqual(needs.status, .denied)
        XCTAssertTrue(needs.showsSettingsButton)
        XCTAssertEqual(needs.pane.settingsURL?.query, "Privacy_ListenEvent")

        let unavailable = try XCTUnwrap(row(.unavailable))
        XCTAssertFalse(unavailable.showsSettingsButton)
        XCTAssertEqual(
            unavailable.statusPresentation.text,
            String(localized: "Unavailable", table: "Permissions", bundle: .module)
        )
        XCTAssertNil(unavailable.statusPresentation.dot)

        let unknown = try XCTUnwrap(row(.unknown("later")))
        XCTAssertEqual(unknown.status, .unknown("later"))
        XCTAssertFalse(unknown.showsSettingsButton)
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

        let older = #"{"accessibility":"granted","screen_recording":"granted","automation":[]}"#
        let old = try JSONDecoder().decode(Permissions.self, from: Data(older.utf8))
        XCTAssertNil(old.calendar)
        XCTAssertNil(old.reminders)
    }

    /// The color sits in the dot; the words are the same everywhere.
    func testStatusPresentationForEachGrantState() {
        let granted = permissionStatusPresentation(for: .granted)
        XCTAssertEqual(granted.text, String(localized: "Granted", table: "Permissions", bundle: .module))
        XCTAssertEqual(granted.dot, .statusGreen)

        let denied = permissionStatusPresentation(for: .denied)
        XCTAssertEqual(denied.text, String(localized: "Not granted", table: "Permissions", bundle: .module))
        XCTAssertEqual(denied.dot, .destructive)

        let notAsked = permissionStatusPresentation(for: .notAsked)
        XCTAssertEqual(notAsked.text, String(localized: "Not asked", table: "Permissions", bundle: .module))
        XCTAssertNil(notAsked.dot)
    }

    func testEveryGrantSaysWhatItLetsMaxDo() {
        XCTAssertEqual(
            permissionDetail(for: .screenRecording),
            String(localized: "Lets Max see the screen for desktop work.", table: "Permissions", bundle: .module)
        )
    }

    /// The permission rows' English copy, resolved from the catalog in
    /// en_US: the rows above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    /// (The pane raw values stay English by design and need no pin.)
    func testPermissionRowsAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Accessibility", table: "Permissions"), "Accessibility")
        XCTAssertEqual(englishString("Screen Recording", table: "Permissions"), "Screen Recording")
        XCTAssertEqual(
            englishString("Automation: \("com.example.Fixture")", table: "Permissions"), "Automation: com.example.Fixture"
        )
        XCTAssertEqual(englishString("Granted", table: "Permissions"), "Granted")
        XCTAssertEqual(englishString("Not granted", table: "Permissions"), "Not granted")
        XCTAssertEqual(englishString("Not asked", table: "Permissions"), "Not asked")
        XCTAssertEqual(englishString("Full Disk Access", table: "Permissions"), "Full Disk Access")
        XCTAssertEqual(englishString("Lets Max read your Messages.", table: "Permissions"), "Lets Max read your Messages.")
        XCTAssertEqual(englishString("Esc to stop", table: "Permissions"), "Esc to stop")
        XCTAssertEqual(englishString("Input Monitoring", table: "Permissions"), "Input Monitoring")
        XCTAssertEqual(englishString("Unavailable", table: "Permissions"), "Unavailable")
        XCTAssertEqual(englishString("Calendar", table: "Permissions"), "Calendar")
        XCTAssertEqual(englishString("Calendars", table: "Permissions"), "Calendars")
        XCTAssertEqual(englishString("Reminders", table: "Permissions"), "Reminders")
        XCTAssertEqual(
            englishString("Lets Max read your calendar.", table: "Permissions"), "Lets Max read your calendar."
        )
        XCTAssertEqual(
            englishString("Lets Max read your reminders.", table: "Permissions"), "Lets Max read your reminders."
        )
    }

    /// Task 870: every grant but Full Disk Access and the microphone
    /// can be asked for; Calendar and Reminders ride the original
    /// feature, the rest need `permission_request_all`, so an older
    /// engine is never sent a kind it refuses.
    func testRequestKindsMapPanesAndFeatures() {
        let kinds: [(PermissionPane, PermissionRequestKind, String)] = [
            (.accessibility, .accessibility, "accessibility"),
            (.screenRecording, .screenRecording, "screen_recording"),
            (.inputMonitoring, .inputMonitoring, "input_monitoring"),
            (.contacts, .contacts, "contacts"),
            (.calendar, .calendar, "calendar"),
            (.reminders, .reminders, "reminders"),
            (.automation, .automation, "automation"),
        ]
        for (pane, kind, wire) in kinds {
            XCTAssertEqual(PermissionRequestKind(pane: pane), kind)
            XCTAssertEqual(kind.rawValue, wire)
        }
        XCTAssertNil(PermissionRequestKind(pane: .fullDiskAccess))
        XCTAssertNil(PermissionRequestKind(pane: .microphone))
        XCTAssertEqual(PermissionRequestKind.calendar.requiredFeature, .permissionRequest)
        XCTAssertEqual(PermissionRequestKind.reminders.requiredFeature, .permissionRequest)
        for kind in [PermissionRequestKind.accessibility, .screenRecording,
                     .inputMonitoring, .contacts, .automation] {
            XCTAssertEqual(kind.requiredFeature, .permissionRequestAll)
        }
        XCTAssertEqual(automationBundleID(forRowID: "automation:com.apple.MobileSMS"),
                       "com.apple.MobileSMS")
        XCTAssertNil(automationBundleID(forRowID: "accessibility"))
    }

    /// Task 870: after the ask, the pane opens only where a switch
    /// still needs flipping there.
    func testAskOpensSettingsOnlyWhenAFlipIsStillNeeded() {
        // Registration-only kinds open the pane unless already granted.
        for kind in [PermissionRequestKind.accessibility, .screenRecording, .inputMonitoring] {
            XCTAssertTrue(permissionAskOpensSettings(kind: kind, statusAfterAsk: .denied))
            XCTAssertTrue(permissionAskOpensSettings(kind: kind, statusAfterAsk: .notAsked))
            XCTAssertFalse(permissionAskOpensSettings(kind: kind, statusAfterAsk: .granted))
        }
        // Prompt kinds stay put when granted or still unasked; a refusal,
        // a limited grant, or an ask that could not run opens the pane.
        for kind in [PermissionRequestKind.contacts, .calendar, .reminders, .automation] {
            XCTAssertFalse(permissionAskOpensSettings(kind: kind, statusAfterAsk: .granted))
            XCTAssertFalse(permissionAskOpensSettings(kind: kind, statusAfterAsk: .notAsked))
            XCTAssertTrue(permissionAskOpensSettings(kind: kind, statusAfterAsk: .denied))
            XCTAssertTrue(permissionAskOpensSettings(kind: kind, statusAfterAsk: .limited))
            XCTAssertTrue(permissionAskOpensSettings(kind: kind, statusAfterAsk: nil))
        }
    }

    /// Task 870: dictation's refused microphone opens the Microphone
    /// pane, and Full Disk Access can show MaxAgent in Finder.
    func testMicrophonePaneAndMaxAgentPath() {
        XCTAssertEqual(PermissionPane.microphone.settingsURL?.query, "Privacy_Microphone")
        XCTAssertNil(PermissionRequestKind(pane: .microphone))
        #if os(macOS)
        XCTAssertEqual(microphoneSettingsURL, PermissionPane.microphone.settingsURL)
        XCTAssertEqual(
            maxAgentAppURL(bundleURL: URL(fileURLWithPath: "/Applications/Max.app")).path,
            "/Applications/Max.app/Contents/Library/LoginItems/MaxAgent.app"
        )
        #endif
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
