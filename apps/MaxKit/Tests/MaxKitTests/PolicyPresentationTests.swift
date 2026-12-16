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
            "Bu cihaz daha gevşek izinleri henüz onaylayamıyor. Mac’inden bu cihazı kaldır, sonra yeniden eşleştir."
        )
        XCTAssertNil(policyLooseningFootnote(availability: .canSign, locale: turkish))
    }

    /// The one Default footnote names both chat modes the way the chat does.
    func testDefaultFootnoteNamesBothModes() {
        let inEnglish = policyDefaultFootnote(locale: english)
        XCTAssertTrue(inEnglish.contains("“Ask before risky actions”"), inEnglish)
        XCTAssertTrue(inEnglish.contains("“Full Auto”"), inEnglish)
        // Full Auto's Default has the tainted-chat exception (task 319).
        XCTAssertTrue(inEnglish.contains("read outside content"), inEnglish)
        let inTurkish = policyDefaultFootnote(locale: turkish)
        XCTAssertTrue(inTurkish.contains("“Riskli işlemlerden önce sor”"), inTurkish)
        XCTAssertTrue(inTurkish.contains("“Tam Otomatik”"), inTurkish)
        XCTAssertTrue(inTurkish.contains("dış içerik okumuş"), inTurkish)
    }

    /// While Never ask is on, only Block stays editable, in both
    /// directions; Ask and Allow moves lock until it goes off (task 830).
    func testNeverAskLocksNonBlockChoices() {
        let asking = category(.payment, .ask, askRisky: .ask, fullAuto: .ask)
        for choice in [PolicyChoice.inherit, .allow] {
            XCTAssertFalse(policyChoiceIsEnabled(
                choice, for: asking, availability: .canSign, neverAsk: true), "\(choice)")
        }
        for choice in [PolicyChoice.ask, .block] {
            XCTAssertTrue(policyChoiceIsEnabled(
                choice, for: asking, availability: .canSign, neverAsk: true), "\(choice)")
        }
        let blocked = category(.payment, .block, askRisky: .block, fullAuto: .block)
        XCTAssertTrue(policyChoiceIsEnabled(
            .ask, for: blocked, availability: .canSign, neverAsk: true))
        XCTAssertEqual(neverAskTitle(locale: english), "Never ask")
        XCTAssertEqual(neverAskTitle(locale: turkish), "Hiç sorma")
        XCTAssertTrue(neverAskFooter(locale: english).contains("Block still blocks"))
        XCTAssertTrue(neverAskFooter(locale: turkish).contains("Engelle yine engeller"))
    }

    /// The confirmation says actions already waiting for approval may
    /// continue at once when the mode turns on, in both languages
    /// (task 929).
    func testNeverAskConfirmationNamesWaitingActions() {
        XCTAssertTrue(
            neverAskConfirmBody(locale: english)
                .contains("Actions already waiting for approval may continue immediately.")
        )
        XCTAssertTrue(
            neverAskConfirmBody(locale: turkish)
                .contains("Onay bekleyen eylemler hemen devam edebilir.")
        )
    }

    /// Task 933: the checking pill's words in both languages, and
    /// the caption contrast behind `textPrimary` words on the 12%
    /// green tint — green words fall under 4.5:1 in light mode.
    func testNeverAskCheckingTitleAndCaptionContrast() {
        XCTAssertEqual(neverAskCheckingTitle(locale: english), "Never ask: checking")
        XCTAssertEqual(
            neverAskCheckingTitle(locale: turkish), "Hiç sorma: kontrol ediliyor")
        for ground in [MaxTheme.ColorToken.background, .surface] {
            for dark in [false, true] {
                let tint = blend(
                    MaxTheme.ColorToken.statusGreen.pair, over: ground.pair,
                    alpha: 0.12, dark: dark
                )
                let words = dark
                    ? MaxTheme.ColorToken.textPrimary.pair.dark
                    : MaxTheme.ColorToken.textPrimary.pair.light
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(words, tint), 4.5, "\(ground) dark=\(dark)")
            }
        }
        let lightTint = blend(
            MaxTheme.ColorToken.statusGreen.pair,
            over: MaxTheme.ColorToken.surface.pair, alpha: 0.12, dark: false
        )
        XCTAssertLessThan(
            MaxContrast.ratio(MaxTheme.ColorToken.statusGreen.pair.light, lightTint), 4.5)
    }

    /// `color` at `alpha` over `ground`, as the pill's tint renders.
    private func blend(
        _ color: MaxTheme.ColorPair, over ground: MaxTheme.ColorPair,
        alpha: Double, dark: Bool
    ) -> String {
        func channels(_ hex: String) -> [Double] {
            [1, 3, 5].map { Double(Int(hex.dropFirst($0).prefix(2), radix: 16)!) }
        }
        let top = channels(dark ? color.dark : color.light)
        let bottom = channels(dark ? ground.dark : ground.light)
        let mixed = zip(top, bottom).map { Int((alpha * $0 + (1 - alpha) * $1).rounded()) }
        return "#" + mixed.map { String(format: "%02X", $0) }.joined()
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
            accessibility: .denied, screenRecording: .granted, automation: [], escStop: nil
        )
        let granted = Permissions(
            accessibility: .granted, screenRecording: .granted, automation: [], escStop: nil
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
            automation: [Permissions.Automation(bundleID: "com.example.App", status: .denied)],
            escStop: nil
        )
        XCTAssertEqual(
            policyGrantRows(permissions, surface: .phone, appNames: [:]).map(\.id),
            ["accessibility", "screen-recording"]
        )
        XCTAssertEqual(
            policyGrantRows(permissions, surface: .mac, appNames: [:]).map(\.id),
            ["accessibility", "screen-recording", "automation:com.example.App"]
        )
    }

    /// Task 695: both surfaces show the Esc-stop row; the phone's detail
    /// says granting happens on the Mac.
    func testEscStopRowShowsOnThePhoneAndTheMac() throws {
        let permissions = Permissions(
            accessibility: .granted, screenRecording: .granted, automation: [],
            escStop: .needsInputMonitoring
        )
        let phone = try XCTUnwrap(
            policyGrantRows(permissions, surface: .phone, appNames: [:])
                .first { $0.id == "esc-stop" }
        )
        XCTAssertEqual(
            phone.detail,
            String(
                localized: "Press Esc twice to stop Max. Granting happens on your Mac.",
                table: "Permissions", bundle: .module
            )
        )
        let mac = try XCTUnwrap(
            policyGrantRows(permissions, surface: .mac, appNames: [:])
                .first { $0.id == "esc-stop" }
        )
        XCTAssertTrue(mac.showsSettingsButton)
        XCTAssertNotEqual(mac.detail, phone.detail)
    }

    /// Task 611: both surfaces show whether Max can read Messages.
    func testFullDiskAccessShowsOnThePhoneAndTheMac() {
        let permissions = Permissions(
            accessibility: .granted, screenRecording: .granted,
            automation: [Permissions.Automation(bundleID: "com.apple.MobileSMS", status: .granted)],
            fullDiskAccess: .granted, escStop: nil
        )
        XCTAssertEqual(
            policyGrantRows(permissions, surface: .phone, appNames: [:]).map(\.id),
            ["accessibility", "screen-recording", "full-disk-access"]
        )
        XCTAssertEqual(
            policyGrantRows(permissions, surface: .mac, appNames: [:]).map(\.id),
            ["accessibility", "screen-recording", "full-disk-access", "automation:com.apple.MobileSMS"]
        )
    }

    /// Task 246: the stored per-site rules section shows only once a
    /// rule exists, and its words name the exact-site allowance in
    /// both languages.
    func testSiteRulesSectionShowsOnlyWithARule() {
        let none = PermissionPolicy(revision: 1, categories: [])
        XCTAssertFalse(policyShowsSiteRules(none))
        let rule = SiteRule(scheme: "https", host: "example.com")
        let stored = PermissionPolicy(revision: 2, categories: [], siteRules: [rule])
        XCTAssertTrue(policyShowsSiteRules(stored))
        XCTAssertEqual(policySiteRulesHeader(locale: english), "Always allowed sites")
        XCTAssertEqual(policySiteRulesHeader(locale: turkish), "Her zaman izin verilen siteler")
        XCTAssertTrue(policySiteRulesFooter(locale: english).contains("Subdomains still ask"))
        XCTAssertTrue(policySiteRulesFooter(locale: turkish).contains("Alt alan adları yine sorar"))
        XCTAssertEqual(policySiteRuleRemoveLabel(locale: english), "Remove")
        XCTAssertEqual(policySiteRuleRemoveLabel(locale: turkish), "Kaldır")
        XCTAssertEqual(
            policySiteRuleRemoveAccessibilityLabel(rule, locale: english),
            "Remove https://example.com"
        )
        XCTAssertEqual(
            policySiteRuleRemoveAccessibilityLabel(rule, locale: turkish),
            "https://example.com için izni kaldır"
        )
        XCTAssertTrue(
            policySiteRuleRemoveUnavailableMessage(locale: english).contains("Update Max")
        )
        XCTAssertTrue(
            policySiteRuleRemoveUnavailableMessage(locale: turkish).contains("Max’ı güncelle, sonra tekrar dene")
        )
    }

    /// A stale revision or an already-removed rule reloads the
    /// screen; every other refusal only reports.
    func testSiteRuleRefusalsThatReload() {
        XCTAssertTrue(policyRefusalReloads(.staleRevision))
        XCTAssertTrue(policyRefusalReloads(.unknownSiteRule))
        XCTAssertFalse(policyRefusalReloads(.needsDeviceProof))
        XCTAssertFalse(policyRefusalReloads(.unknownCategory))
        XCTAssertFalse(policyRefusalReloads(.unexpected))
    }
}
