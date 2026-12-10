import Foundation
import XCTest
@testable import MaxKit

final class SettingsCatalogTests: XCTestCase {

    /// The three groups and their rows, in the order of the reference screens.
    func testGroupsMatchTheReferenceOrder() {
        let titles = SettingsCatalog.groups.map { $0.map(\.title) }

        XCTAssertEqual(titles, [
            [
                String(localized: "Connectors", bundle: .module),
                String(localized: "Devices", bundle: .module),
                String(localized: "Wallet", bundle: .module),
                String(localized: "Credentials", bundle: .module),
                String(localized: "Permissions", bundle: .module),
                String(localized: "Channels", bundle: .module),
            ],
            [
                String(localized: "Notifications", bundle: .module),
                String(localized: "Appearance", bundle: .module),
                String(localized: "Browser", bundle: .module),
                String(localized: "App lock", bundle: .module),
                String(localized: "Alarms", bundle: .module),
            ],
            [
                String(localized: "Invite", bundle: .module),
                String(localized: "Data controls", bundle: .module),
            ],
        ])
    }

    /// Every icon in the design's settings line is the one the row uses.
    func testRowsUseTheDesignIcons() {
        let icons = Dictionary(
            uniqueKeysWithValues: SettingsCatalog.rows.map { ($0.title, $0.icon) }
        )

        XCTAssertEqual(icons[String(localized: "Connectors", bundle: .module)], .plug)
        XCTAssertEqual(icons[String(localized: "Devices", bundle: .module)], .smartphone)
        XCTAssertEqual(icons[String(localized: "Credentials", bundle: .module)], .keyRound)
        XCTAssertEqual(icons[String(localized: "Permissions", bundle: .module)], .hand)
        XCTAssertEqual(icons[String(localized: "Channels", bundle: .module)], .chat)
        XCTAssertEqual(icons[String(localized: "Appearance", bundle: .module)], .brush)
        XCTAssertEqual(icons[String(localized: "Browser", bundle: .module)], .globe)
        XCTAssertEqual(icons[String(localized: "App lock", bundle: .module)], .scanFace)
        XCTAssertEqual(icons[String(localized: "Alarms", bundle: .module)], .alarmClock)
        XCTAssertEqual(icons[String(localized: "Invite", bundle: .module)], .userPlus)
        XCTAssertEqual(icons[String(localized: "Data controls", bundle: .module)], .lock)
    }

    /// The settings titles' English copy, resolved from the catalog in
    /// en_US: the titles above compare against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testSettingsTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Connectors"), "Connectors")
        XCTAssertEqual(englishString("Devices"), "Devices")
        XCTAssertEqual(englishString("Wallet"), "Wallet")
        XCTAssertEqual(englishString("Credentials"), "Credentials")
        XCTAssertEqual(englishString("Permissions"), "Permissions")
        XCTAssertEqual(englishString("Channels"), "Channels")
        XCTAssertEqual(englishString("Notifications"), "Notifications")
        XCTAssertEqual(englishString("Appearance"), "Appearance")
        XCTAssertEqual(englishString("Browser"), "Browser")
        XCTAssertEqual(englishString("App lock"), "App lock")
        XCTAssertEqual(englishString("Alarms"), "Alarms")
        XCTAssertEqual(englishString("Invite"), "Invite")
        XCTAssertEqual(englishString("Data controls"), "Data controls")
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

        XCTAssertTrue(identifiers.isSuperset(of: ["Appearance", "Permissions"]))
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
