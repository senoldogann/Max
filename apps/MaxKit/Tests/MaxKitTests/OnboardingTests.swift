import Foundation
import XCTest
@testable import MaxKit

/// The pure onboarding rules: the step order, what Done waits for, the dictation model row
/// and the destructive tint the Mac buttons use.
final class OnboardingTests: XCTestCase {

    private func permissions(
        accessibility: PermissionState, screenRecording: PermissionState,
        automation: [Permissions.Automation] = []
    ) -> Permissions {
        Permissions(
            accessibility: accessibility,
            screenRecording: screenRecording,
            automation: automation, escStop: nil
        )
    }

    func testStepsAreAccessibilityScreenRecordingThenAutomation() {
        let steps = onboardingSteps(
            permissions: permissions(
                accessibility: .granted,
                screenRecording: .denied,
                automation: [
                    .init(bundleID: "com.apple.Terminal", status: .granted),
                    .init(bundleID: "com.apple.Safari", status: .notAsked),
                ]
            ),
            appNames: ["com.apple.Terminal": "Terminal"]
        )

        XCTAssertEqual(
            steps.map(\.title),
            [
                String(localized: "Accessibility", table: "Permissions", bundle: .module),
                String(localized: "Screen Recording", table: "Permissions", bundle: .module),
                String(localized: "Automation: \("Terminal")", table: "Permissions", bundle: .module),
                String(localized: "Automation: \("com.apple.Safari")", table: "Permissions", bundle: .module),
            ]
        )
        XCTAssertEqual(steps.map(\.status), [.granted, .denied, .granted, .notAsked])
        XCTAssertEqual(steps.map(\.pane), [.accessibility, .screenRecording, .automation, .automation])
        XCTAssertEqual(
            steps.map(\.requirement), [.required, .required, .optional, .optional]
        )
        XCTAssertEqual(steps[1].detail, permissionDetail(for: .screenRecording))
    }

    /// Full Disk Access only reads Messages, so Done never waits for it (task 611).
    func testFullDiskAccessIsAnOptionalStep() {
        let steps = onboardingSteps(
            permissions: Permissions(
                accessibility: .granted, screenRecording: .granted, automation: [],
                fullDiskAccess: .denied, escStop: nil
            ),
            appNames: [:]
        )
        XCTAssertEqual(steps.map(\.pane), [.accessibility, .screenRecording, .fullDiskAccess])
        XCTAssertEqual(steps.map(\.requirement), [.required, .required, .optional])
        XCTAssertTrue(onboardingIsComplete(steps))
    }

    /// Esc to stop is optional in onboarding: Done never waits for the
    /// Input Monitoring grant, and an unavailable row offers no button.
    func testEscStopIsAnOptionalStep() {
        let steps = onboardingSteps(
            permissions: Permissions(
                accessibility: .granted, screenRecording: .granted, automation: [],
                escStop: .unavailable
            ),
            appNames: [:]
        )
        XCTAssertEqual(steps.map(\.pane), [.accessibility, .screenRecording, .inputMonitoring])
        XCTAssertEqual(steps.map(\.requirement), [.required, .required, .optional])
        XCTAssertFalse(steps[2].showsSettingsButton)
        XCTAssertTrue(onboardingIsComplete(steps))
    }

    /// Calendar and Reminders only serve their tools, so Done never
    /// waits for them either (task 440).
    func testCalendarAndRemindersAreOptionalSteps() {
        let steps = onboardingSteps(
            permissions: Permissions(
                accessibility: .granted, screenRecording: .granted, automation: [],
                calendar: .notAsked, reminders: .denied, escStop: nil
            ),
            appNames: [:]
        )
        XCTAssertEqual(steps.map(\.pane), [.accessibility, .screenRecording, .calendar, .reminders])
        XCTAssertEqual(steps.map(\.requirement), [.required, .required, .optional, .optional])
        XCTAssertTrue(onboardingIsComplete(steps))
    }

    /// Done waits only for the two grants Max needs: an Automation row
    /// macOS has not asked about yet can never block it.
    func testOnboardingIsCompleteWhenTheRequiredGrantsAreGranted() {
        let unaskedAutomation = onboardingSteps(
            permissions: permissions(
                accessibility: .granted, screenRecording: .granted,
                automation: [.init(bundleID: "com.apple.Safari", status: .notAsked)]
            ),
            appNames: [:]
        )
        XCTAssertTrue(onboardingIsComplete(unaskedAutomation))

        let screenMissing = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .denied),
            appNames: [:]
        )
        XCTAssertFalse(onboardingIsComplete(screenMissing))

        let accessibilityUnasked = onboardingSteps(
            permissions: permissions(accessibility: .notAsked, screenRecording: .granted),
            appNames: [:]
        )
        XCTAssertFalse(onboardingIsComplete(accessibilityUnasked))
        XCTAssertFalse(onboardingIsComplete([]))
    }

    func testAutomationReportAddsOneRowPerBundleAndNoneWhenEmpty() {
        let withoutTargets = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .granted),
            appNames: [:]
        )
        XCTAssertEqual(withoutTargets.count, 2)
        XCTAssertFalse(withoutTargets.contains { $0.pane == .automation })
    }

    // MARK: - Dictation model states

    func testDictationModelStatusText() {
        XCTAssertEqual(dictationModelStatusText(.unknown), String(localized: "Checking…", table: "Shared", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.installed), String(localized: "Installed", table: "Permissions", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.missing), String(localized: "Not installed", table: "Permissions", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.downloading), String(localized: "Downloading…", table: "Permissions", bundle: .module))
        XCTAssertEqual(
            dictationModelStatusText(.failed("no connection")),
            String(localized: "Could not download. \("no connection")", table: "Permissions", bundle: .module)
        )
    }

    /// The onboarding copy's English values, resolved from the catalog in
    /// en_US: the titles, labels and status lines above compare against
    /// the catalog in the machine's locale, so this test pins the keys'
    /// English values. (The dictation language name is verbatim — a
    /// language's own name — and needs no catalog pin.)
    func testOnboardingCopyIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Accessibility", table: "Permissions"), "Accessibility")
        XCTAssertEqual(englishString("Screen Recording", table: "Permissions"), "Screen Recording")
        XCTAssertEqual(
            englishString("Automation: \("com.apple.Terminal")", table: "Permissions"), "Automation: com.apple.Terminal"
        )
        XCTAssertEqual(englishString("Dictation model", table: "Localizable"), "Dictation model")
        XCTAssertEqual(englishString("Not asked", table: "Permissions"), "Not asked")
        XCTAssertEqual(englishString("Checking…", table: "Shared"), "Checking…")
        XCTAssertEqual(englishString("Installed", table: "Permissions"), "Installed")
        XCTAssertEqual(englishString("Not installed", table: "Permissions"), "Not installed")
        XCTAssertEqual(englishString("Downloading…", table: "Permissions"), "Downloading…")
        XCTAssertEqual(
            englishString("Could not download. \("no connection")", table: "Permissions"), "Could not download. no connection"
        )
    }

    func testDictationLanguageName() {
        XCTAssertEqual(dictationLanguageName(stored: "tr-TR"), "Türkçe")
        XCTAssertEqual(dictationLanguageName(stored: "en-US"), "English")
        XCTAssertEqual(dictationLanguageName(stored: "de-DE"), "de-DE")
    }

    // MARK: - Destructive control

    /// The Mac buttons look destructive through `.tint`, because `role: .destructive`
    /// does not tint a bordered button. The tint must be the design's destructive token.
    func testDestructiveButtonTintIsTheDesignToken() {
        XCTAssertEqual(destructiveButtonTint, .destructive)
        XCTAssertEqual(destructiveButtonTint.pair.light, "#E5484D")
        XCTAssertEqual(destructiveButtonTint.pair.dark, "#E5484D")

        let rgb = MaxHex.components(destructiveButtonTint.pair.light)
        XCTAssertEqual(rgb.red, 0.898, accuracy: 0.001)
        XCTAssertEqual(rgb.green, 0.282, accuracy: 0.001)
        XCTAssertEqual(rgb.blue, 0.302, accuracy: 0.001)
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
