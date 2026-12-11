import Foundation
import XCTest
@testable import MaxKit

/// The Permissions screen's row decisions: catalog order, which menu
/// choices are enabled, the Default hint, and the grant rows per surface.
final class PolicyPresentationTests: XCTestCase {
    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")

    private func category(
        _ id: PolicyCategoryID, _ choice: PolicyChoice,
        askRisky: PolicyEffect, fullAuto: PolicyEffect
    ) -> PolicyCategory {
        PolicyCategory(
            id: id, choice: choice,
            effective: PolicyEffects(askRisky: askRisky, fullAuto: fullAuto)
        )
    }

    func testRowsShowInCatalogOrderWithUnknownRowsLast() {
        let policy = PermissionPolicy(revision: 1, categories: [
            category(.send, .block, askRisky: .block, fullAuto: .block),
            category(.unknown("future_area"), .allow, askRisky: .allow, fullAuto: .allow),
            category(.webBrowsing, .inherit, askRisky: .allow, fullAuto: .allow),
        ])
        XCTAssertEqual(
            policyRowsInCatalogOrder(policy).map(\.id),
            [.webBrowsing, .send, .unknown("future_area")]
        )
    }

    /// Tightening and the current choice stay enabled; loosening is
    /// disabled on a device that cannot sign, which the footnote
    /// explains, and enabled on one that can.
    func testLooseningChoicesAreDisabledWithoutAKey() {
        let blocked = category(.delete, .block, askRisky: .block, fullAuto: .block)
        XCTAssertEqual(
            policyChoiceOptions(for: blocked), [.inherit, .allow, .ask, .block]
        )
        XCTAssertTrue(policyChoiceIsEnabled(.block, for: blocked, availability: .unenrolled))
        XCTAssertFalse(policyChoiceIsEnabled(.ask, for: blocked, availability: .unenrolled))
        XCTAssertFalse(policyChoiceIsEnabled(.allow, for: blocked, availability: .unenrolled))
        // Inherit would allow Delete in Full Auto, so it loosens too.
        XCTAssertFalse(policyChoiceIsEnabled(.inherit, for: blocked, availability: .unenrolled))

        let allowed = category(.webBrowsing, .allow, askRisky: .allow, fullAuto: .allow)
        for choice in policyChoiceOptions(for: allowed) {
            XCTAssertTrue(policyChoiceIsEnabled(choice, for: allowed, availability: .unenrolled), "\(choice)")
        }
    }

    func testInvalidRowOnlyOffersBlock() {
        let invalid = category(.memory, .invalid, askRisky: .block, fullAuto: .block)
        XCTAssertEqual(policyChoiceOptions(for: invalid), [.block])
        XCTAssertTrue(policyChoiceIsEnabled(.block, for: invalid, availability: .unenrolled))
        XCTAssertFalse(policyChoiceIsEnabled(.allow, for: invalid, availability: .unenrolled))
        XCTAssertEqual(
            policyInvalidMessage(locale: turkish), "Okunamadı. Onarmak için Engelle’yi seç."
        )
    }

    func testFootnoteOnlyWhenALooseningChoiceIsDisabled() {
        let loose = PermissionPolicy(revision: 1, categories: [
            category(.webBrowsing, .allow, askRisky: .allow, fullAuto: .allow),
        ])
        XCTAssertFalse(policyHasDisabledLoosening(loose, availability: .unenrolled))
        let tight = PermissionPolicy(revision: 2, categories: [
            category(.webBrowsing, .allow, askRisky: .allow, fullAuto: .allow),
            category(.payment, .ask, askRisky: .ask, fullAuto: .ask),
        ])
        XCTAssertTrue(policyHasDisabledLoosening(tight, availability: .unenrolled))
        XCTAssertFalse(policyHasDisabledLoosening(tight, availability: .canSign))
        XCTAssertEqual(
            policyLooseningFootnote(availability: .unenrolled, locale: turkish),
            "Bu cihaz daha gevşek izinleri henüz onaylayamıyor. "
                + "Mac’inden bu cihazı kaldır, sonra yeniden eşleştir."
        )
        XCTAssertNil(policyLooseningFootnote(availability: .canSign, locale: turkish))
    }

    /// The hint reads the engine's `effective` values and only shows when
    /// the two modes differ on a Default row.
    func testDefaultHintReadsTheEffectiveValues() {
        let payment = category(.payment, .inherit, askRisky: .ask, fullAuto: .allow)
        XCTAssertEqual(
            policyDefaultHint(for: payment, locale: english),
            "Asks when “Ask before risky actions” is on, allows when it’s off"
        )
        XCTAssertEqual(
            policyDefaultHint(for: payment, locale: turkish),
            "“Riskli işlemlerden önce sor” açıkken sorar, kapalıyken izin verir"
        )
        let web = category(.webBrowsing, .inherit, askRisky: .allow, fullAuto: .allow)
        XCTAssertNil(policyDefaultHint(for: web, locale: english))
        let explicit = category(.payment, .ask, askRisky: .ask, fullAuto: .allow)
        XCTAssertNil(policyDefaultHint(for: explicit, locale: english))
    }

    func testStaleRevisionMessageReadsInBothLanguages() {
        XCTAssertEqual(
            policyStaleRevisionMessage(locale: english),
            "Permissions changed on another device. Showing the latest."
        )
        XCTAssertEqual(
            policyStaleRevisionMessage(locale: turkish),
            "İzinler başka bir cihazda değişti. Güncel ayarlar gösteriliyor."
        )
    }

    /// Mac control effectively Allow with Accessibility missing warns;
    /// granted, or effectively Ask/Block in both modes, does not.
    func testAccessibilityWarningNeedsAllowAndAMissingGrant() {
        let policy = PermissionPolicy(revision: 1, categories: [
            category(.desktopControl, .inherit, askRisky: .allow, fullAuto: .allow),
        ])
        let missing = Permissions(
            accessibility: .denied, screenRecording: .granted, automation: []
        )
        let granted = Permissions(
            accessibility: .granted, screenRecording: .granted, automation: []
        )
        XCTAssertTrue(
            policyShowsAccessibilityWarning(policy: policy, permissions: missing)
        )
        XCTAssertFalse(
            policyShowsAccessibilityWarning(policy: policy, permissions: granted)
        )
        XCTAssertFalse(policyShowsAccessibilityWarning(policy: nil, permissions: missing))
        XCTAssertFalse(policyShowsAccessibilityWarning(policy: policy, permissions: nil))
        XCTAssertEqual(
            policyAccessibilityOffMessage(locale: turkish),
            "Mac’inde Erişilebilirlik kapalı"
        )

        let asking = PermissionPolicy(revision: 2, categories: [
            category(.desktopControl, .ask, askRisky: .ask, fullAuto: .ask),
        ])
        XCTAssertFalse(
            policyShowsAccessibilityWarning(policy: asking, permissions: missing)
        )
    }

    /// The phone's grant rows never include Automation; the Mac's do.
    func testGrantRowsHideAutomationOnThePhone() {
        let permissions = Permissions(
            accessibility: .granted, screenRecording: .denied,
            automation: [Permissions.Automation(bundleID: "com.example.App", status: .denied)]
        )
        XCTAssertEqual(
            policyGrantRows(permissions, showsAutomation: false).map(\.id),
            ["accessibility", "screen-recording"]
        )
        XCTAssertEqual(
            policyGrantRows(permissions, showsAutomation: true).map(\.id),
            ["accessibility", "screen-recording", "automation:com.example.App"]
        )
    }
}
