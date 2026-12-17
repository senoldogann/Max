import AppIntents
import XCTest
@testable import MaxKit

/// The screens a link and an intent can name.
final class MaxScreenTests: XCTestCase {

    func testRawValuesAreTheWordsALinkUses() {
        XCTAssertEqual(
            MaxScreen.allCases.map(\.rawValue),
            ["chat", "activity", "feed", "ideas", "goals", "schedules", "approvals"]
        )
    }

    func testEveryScreenHasANameOfItsOwn() {
        let titles = MaxScreen.allCases.map(\.title)
        XCTAssertTrue(titles.allSatisfy { !$0.isEmpty })
        XCTAssertEqual(Set(titles).count, MaxScreen.allCases.count)
    }

    /// The two screens MaxKit did not name before this change resolve from
    /// its own catalog, as the others do.
    func testFeedAndIdeasResolveInTurkish() {
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(
            String(localized: LocalizedStringResource("Feed", table: "Intents", locale: turkish, bundle: .module)),
            "Akış"
        )
        XCTAssertEqual(
            String(localized: LocalizedStringResource("Ideas", table: "Intents", locale: turkish, bundle: .module)),
            "Fikirler"
        )
    }

    /// The Shortcuts app lists exactly the screens a link can carry.
    func testTheIntentEnumCoversEveryScreen() {
        XCTAssertEqual(
            Set(MaxScreen.caseDisplayRepresentations.keys),
            Set(MaxScreen.allCases)
        )
    }
}
