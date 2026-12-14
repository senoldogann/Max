import Foundation
import XCTest
@testable import MaxKit

final class SettingsCatalogTests: XCTestCase {

    /// Only the built rows are listed, in one group: Devices, Permissions,
    /// Appearance, Dictation, About. A row for an unbuilt screen returns
    /// when it is built.
    func testGroupsListOnlyTheBuiltRows() {
        let titles = SettingsCatalog.groups.map { $0.map(\.title) }

        XCTAssertEqual(titles, [
            [
                String(localized: "Devices", bundle: .module),
                String(localized: "Permissions", bundle: .module),
                String(localized: "Appearance", bundle: .module),
                String(localized: "Dictation", bundle: .module),
                String(localized: "About", bundle: .module),
            ],
        ])
    }

    /// Every icon in the design's settings line is the one the row uses.
    func testRowsUseTheDesignIcons() {
        let icons = Dictionary(
            uniqueKeysWithValues: SettingsCatalog.rows.map { ($0.title, $0.icon) }
        )

        XCTAssertEqual(icons[String(localized: "Devices", bundle: .module)], .smartphone)
        XCTAssertEqual(icons[String(localized: "Permissions", bundle: .module)], .hand)
        XCTAssertEqual(icons[String(localized: "Appearance", bundle: .module)], .brush)
        XCTAssertEqual(icons[String(localized: "Dictation", bundle: .module)], .microphone)
        XCTAssertEqual(icons[String(localized: "About", bundle: .module)], .info)
    }

    /// The settings titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testSettingsTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Devices"), "Devices")
        XCTAssertEqual(englishString("Permissions"), "Permissions")
        XCTAssertEqual(englishString("Appearance"), "Appearance")
        XCTAssertEqual(englishString("Dictation"), "Dictation")
        XCTAssertEqual(englishString("About"), "About")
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
            identifiers, ["Devices", "Permissions", "Appearance", "Dictation", "About"])
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
