import Foundation
import XCTest
@testable import MaxKit

/// The pure onboarding rules: the step order, the grant states, the dictation model row
/// and the destructive tint the Mac buttons use.
final class OnboardingTests: XCTestCase {

    private func permissions(
        accessibility: PermissionState, screenRecording: PermissionState,
        automation: [Permissions.Automation] = []
    ) -> Permissions {
        Permissions(
            accessibility: accessibility,
            screenRecording: screenRecording,
            automation: automation
        )
    }

    func testStepsAreAccessibilityScreenRecordingAutomationThenDictation() {
        let steps = onboardingSteps(
            permissions: permissions(
                accessibility: .granted,
                screenRecording: .denied,
                automation: [
                    .init(bundleID: "com.apple.Terminal", status: .granted),
                    .init(bundleID: "com.apple.Safari", status: .notAsked),
                ]
            ),
            dictationModelInstalled: false
        )

        XCTAssertEqual(
            steps.map(\.title),
            [
                String(localized: "Accessibility", bundle: .module),
                String(localized: "Screen Recording", bundle: .module),
                String(localized: "Automation: \("com.apple.Terminal")", bundle: .module),
                String(localized: "Automation: \("com.apple.Safari")", bundle: .module),
                String(localized: "Dictation model", bundle: .module),
            ]
        )
        XCTAssertEqual(steps.map(\.state), [.done, .missing, .done, .notAsked, .missing])
        XCTAssertEqual(steps.map(\.pane), [
            .accessibility, .screenRecording, .automation, .automation, nil,
        ])
    }

    func testEveryGrantStateMapsToAStepState() {
        XCTAssertEqual(onboardingStepState(for: .granted), .done)
        XCTAssertEqual(onboardingStepState(for: .denied), .missing)
        XCTAssertEqual(onboardingStepState(for: .notAsked), .notAsked)
        XCTAssertEqual(onboardingStepState(for: .granted).label, String(localized: "Done", bundle: .module))
        XCTAssertEqual(onboardingStepState(for: .denied).label, String(localized: "Missing", bundle: .module))
        XCTAssertEqual(onboardingStepState(for: .notAsked).label, String(localized: "Not asked", bundle: .module))
    }

    func testDictationStepDependsOnlyOnTheModel() {
        XCTAssertEqual(dictationStepState(installed: true), .done)
        XCTAssertEqual(dictationStepState(installed: false), .missing)
    }

    func testOnboardingIsCompleteOnlyWhenEveryStepIsDone() {
        let allGranted = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .granted),
            dictationModelInstalled: true
        )
        XCTAssertTrue(onboardingIsComplete(allGranted))

        let modelMissing = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .granted),
            dictationModelInstalled: false
        )
        XCTAssertFalse(onboardingIsComplete(modelMissing))

        let notAsked = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .notAsked),
            dictationModelInstalled: true
        )
        XCTAssertFalse(onboardingIsComplete(notAsked))
        XCTAssertFalse(onboardingIsComplete([]))
    }

    func testAutomationReportAddsOneRowPerBundleAndNoneWhenEmpty() {
        let withoutTargets = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .granted),
            dictationModelInstalled: true
        )
        XCTAssertEqual(withoutTargets.count, 3)
        XCTAssertFalse(withoutTargets.contains { $0.pane == .automation })
    }

    func testTheDictationRowOpensNoSystemSettingsPane() {
        let steps = onboardingSteps(
            permissions: permissions(accessibility: .granted, screenRecording: .granted),
            dictationModelInstalled: false
        )
        let dictation = steps.last
        XCTAssertEqual(dictation?.id, "dictation-model")
        XCTAssertNil(dictation?.pane)
    }

    // MARK: - Dictation model states

    func testDictationModelStatusText() {
        XCTAssertEqual(dictationModelStatusText(.unknown), String(localized: "Checking…", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.installed), String(localized: "Installed", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.missing), String(localized: "Not installed", bundle: .module))
        XCTAssertEqual(dictationModelStatusText(.downloading), String(localized: "Downloading…", bundle: .module))
        XCTAssertEqual(
            dictationModelStatusText(.failed("no connection")),
            String(localized: "Could not download. \("no connection")", bundle: .module)
        )
    }

    /// The onboarding copy's English values, resolved from the catalog in
    /// en_US: the titles, labels and status lines above compare against
    /// the catalog in the machine's locale, so this test pins the keys'
    /// English values. (The dictation language name is verbatim — a
    /// language's own name — and needs no catalog pin.)
    func testOnboardingCopyIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Accessibility"), "Accessibility")
        XCTAssertEqual(englishString("Screen Recording"), "Screen Recording")
        XCTAssertEqual(
            englishString("Automation: \("com.apple.Terminal")"), "Automation: com.apple.Terminal"
        )
        XCTAssertEqual(englishString("Dictation model"), "Dictation model")
        XCTAssertEqual(englishString("Done"), "Done")
        XCTAssertEqual(englishString("Missing"), "Missing")
        XCTAssertEqual(englishString("Not asked"), "Not asked")
        XCTAssertEqual(englishString("Checking…"), "Checking…")
        XCTAssertEqual(englishString("Installed"), "Installed")
        XCTAssertEqual(englishString("Not installed"), "Not installed")
        XCTAssertEqual(englishString("Downloading…"), "Downloading…")
        XCTAssertEqual(
            englishString("Could not download. \("no connection")"), "Could not download. no connection"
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
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
