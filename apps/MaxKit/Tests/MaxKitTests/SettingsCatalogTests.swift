import Foundation
import XCTest
@testable import MaxKit

final class SettingsCatalogTests: XCTestCase {

    /// Only the built rows are listed, in one group: Devices, Permissions,
    /// Approvals, Appearance, Notifications, Dictation, About, Privacy. A row for an unbuilt screen
    /// returns when it is built.
    func testGroupsListOnlyTheBuiltRows() {
        let titles = SettingsCatalog.groups.map { $0.map(\.title) }

        XCTAssertEqual(titles, [
            [
                String(localized: "Devices", table: "Navigation", bundle: .module),
                String(localized: "Permissions", table: "Navigation", bundle: .module),
                String(localized: "Approvals", table: "Navigation", bundle: .module),
                String(localized: "Appearance", table: "Navigation", bundle: .module),
                String(localized: "Notifications", table: "Localizable", bundle: .module),
                String(localized: "Claude", table: "Navigation", bundle: .module),
                String(localized: "Dictation", table: "Navigation", bundle: .module),
                String(localized: "About", table: "Navigation", bundle: .module),
                String(localized: "Privacy", table: "Navigation", bundle: .module),
            ],
        ])
    }

    /// Every icon in the design's settings line is the one the row uses.
    func testRowsUseTheDesignIcons() {
        let icons = Dictionary(
            uniqueKeysWithValues: SettingsCatalog.rows.map { ($0.title, $0.icon) }
        )

        XCTAssertEqual(icons[String(localized: "Devices", table: "Navigation", bundle: .module)], .smartphone)
        XCTAssertEqual(icons[String(localized: "Permissions", table: "Navigation", bundle: .module)], .hand)
        XCTAssertEqual(icons[String(localized: "Approvals", table: "Navigation", bundle: .module)], .shieldCheck)
        XCTAssertEqual(icons[String(localized: "Appearance", table: "Navigation", bundle: .module)], .brush)
        XCTAssertEqual(icons[String(localized: "Notifications", table: "Localizable", bundle: .module)], .bell)
        XCTAssertEqual(icons[String(localized: "Claude", table: "Navigation", bundle: .module)], .zap)
        XCTAssertEqual(icons[String(localized: "Dictation", table: "Navigation", bundle: .module)], .microphone)
        XCTAssertEqual(icons[String(localized: "Privacy", table: "Navigation", bundle: .module)], .shieldCheck)
        XCTAssertEqual(icons[String(localized: "About", table: "Navigation", bundle: .module)], .info)
    }

    /// The settings titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testSettingsTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Devices", table: "Navigation"), "Devices")
        XCTAssertEqual(englishString("Permissions", table: "Navigation"), "Permissions")
        XCTAssertEqual(englishString("Approvals", table: "Navigation"), "Approvals")
        XCTAssertEqual(englishString("Appearance", table: "Navigation"), "Appearance")
        XCTAssertEqual(englishString("Notifications", table: "Localizable"), "Notifications")
        XCTAssertEqual(englishString("Claude", table: "Navigation"), "Claude")
        XCTAssertEqual(englishString("Dictation", table: "Navigation"), "Dictation")
        XCTAssertEqual(englishString("Privacy", table: "Navigation"), "Privacy")
    }

    /// The Privacy and Notifications rows wait on the engine, because their
    /// screens call routes the engine lists as features.
    func testOnlyTheGatedRowsWaitOnAFeature() {
        let gated = SettingsCatalog.rows.filter { $0.feature != nil }

        XCTAssertEqual(gated.map(\.id), ["Notifications", "Claude", "Privacy"])
        XCTAssertEqual(
            gated.compactMap(\.feature), [.pushPreferences, .claudeChoicePhone, .dataExport]
        )
    }

    /// An engine that lists no `data_export` has no privacy routes, so the
    /// sheet leaves the row out instead of opening a screen that cannot load.
    func testThePrivacyRowIsListedOnlyForAnEngineWithDataExport() {
        let withoutExport = SettingsCatalog.rows(for: [.messageEdit])
        XCTAssertFalse(withoutExport.contains { $0.id == "Privacy" })
        XCTAssertFalse(withoutExport.contains { $0.id == "Notifications" })
        XCTAssertEqual(
            withoutExport.map(\.id),
            ["Devices", "Permissions", "Approvals", "Appearance", "Dictation", "About"]
        )

        let withExport = SettingsCatalog.rows(for: Set(EngineFeature.allCases))
        XCTAssertEqual(withExport.map(\.id), SettingsCatalog.rows.map(\.id))
    }

    /// An engine that predates the features list lists none of them, so the
    /// gated row stays hidden there too.
    func testTheGatedRowStaysHiddenWithoutAVersionAnswer() {
        let unknown = SettingsCatalog.rows(for: nil)

        XCTAssertFalse(unknown.contains { $0.id == "Privacy" })
        XCTAssertEqual(SettingsCatalog.groups(for: nil).count, SettingsCatalog.groups.count)
        XCTAssertEqual(englishString("About", table: "Navigation"), "About")
    }

    /// Row identifiers are unique, so the sheet's navigation path stays unique.
    func testRowIdentifiersAreUnique() {
        let identifiers = SettingsCatalog.rows.map(\.id)

        XCTAssertEqual(Set(identifiers).count, identifiers.count)
    }

    /// The sheet routes on the English identifiers, so they hold in every language
    /// while the titles follow the locale.
    func testRoutedIdentifiersAreEnglishInEveryLanguage() {
        let identifiers = Set(SettingsCatalog.rows.map(\.id))

        XCTAssertEqual(
            identifiers,
            ["Devices", "Permissions", "Approvals", "Appearance", "Notifications", "Claude", "Dictation", "About", "Privacy"]
        )
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
