import SwiftUI
import XCTest
@testable import MaxKit

final class AppearanceChoiceTests: XCTestCase {

    /// System forces nothing; Light and Dark pin the matching scheme.
    func testColorSchemeForEachChoice() {
        XCTAssertNil(colorScheme(for: .system))
        XCTAssertEqual(colorScheme(for: .light), .light)
        XCTAssertEqual(colorScheme(for: .dark), .dark)
    }

    /// System pins no AppKit appearance, so the Mac hands its windows back
    /// to the system; Light and Dark pin theirs.
    func testAppearanceNameForEachChoice() {
        XCTAssertNil(appearanceName(for: .system))
        XCTAssertEqual(appearanceName(for: .light), "NSAppearanceNameAqua")
        XCTAssertEqual(appearanceName(for: .dark), "NSAppearanceNameDarkAqua")
    }

    /// The stored raw values and the order Settings shows them in.
    func testRawValuesAndOrder() {
        XCTAssertEqual(AppearanceChoice.allCases, [.system, .light, .dark])
        XCTAssertEqual(
            AppearanceChoice.allCases.map(\.rawValue),
            ["system", "light", "dark"]
        )
        XCTAssertEqual(AppearanceChoice(rawValue: "dark"), .dark)
        XCTAssertNil(AppearanceChoice(rawValue: "sepia"))
    }

    /// Each choice's label.
    func testTitles() {
        XCTAssertEqual(
            AppearanceChoice.allCases.map(\.title),
            [String(localized: "System", table: "Appearance", bundle: .module), String(localized: "Light", table: "Appearance", bundle: .module), String(localized: "Dark", table: "Appearance", bundle: .module)]
        )
    }

    /// The choices' English copy, pinned in en_US.
    func testTitlesAreEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("System", table: "Appearance"), "System")
        XCTAssertEqual(englishString("Light", table: "Appearance"), "Light")
        XCTAssertEqual(englishString("Dark", table: "Appearance"), "Dark")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
