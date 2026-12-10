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
                "Accessibility", "Screen Recording",
                "Automation: com.apple.Terminal", "Automation: com.apple.Safari",
                "Dictation model",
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
        XCTAssertEqual(onboardingStepState(for: .granted).label, "Done")
        XCTAssertEqual(onboardingStepState(for: .denied).label, "Missing")
        XCTAssertEqual(onboardingStepState(for: .notAsked).label, "Not asked")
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
        XCTAssertEqual(dictationModelStatusText(.unknown), "Checking…")
        XCTAssertEqual(dictationModelStatusText(.installed), "Installed")
        XCTAssertEqual(dictationModelStatusText(.missing), "Not installed")
        XCTAssertEqual(dictationModelStatusText(.downloading), "Downloading…")
        XCTAssertEqual(
            dictationModelStatusText(.failed("no connection")),
            "Could not download. no connection"
        )
    }

    func testDictationLanguageName() {
        XCTAssertEqual(dictationLanguageName(stored: "tr-TR"), "Turkish")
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
