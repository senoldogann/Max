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

    /// Each choice's label and leading icon.
    func testTitlesAndIcons() {
        XCTAssertEqual(
            AppearanceChoice.allCases.map(\.title),
            ["System", "Light", "Dark"]
        )
        XCTAssertEqual(
            AppearanceChoice.allCases.map(\.icon),
            [.monitor, .sun, .moon]
        )
    }
}
