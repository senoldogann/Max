import XCTest
@testable import MaxKit

final class SettingsCatalogTests: XCTestCase {

    /// The three groups and their rows, in the order of the reference screens.
    func testGroupsMatchTheReferenceOrder() {
        let titles = SettingsCatalog.groups.map { $0.map(\.title) }

        XCTAssertEqual(titles, [
            ["Connectors", "Devices", "Wallet", "Credentials", "Permissions", "Channels"],
            ["Notifications", "Appearance", "Browser", "App lock", "Alarms"],
            ["Invite", "Data controls"],
        ])
    }

    /// Every icon in the design's settings line is the one the row uses.
    func testRowsUseTheDesignIcons() {
        let icons = Dictionary(
            uniqueKeysWithValues: SettingsCatalog.rows.map { ($0.title, $0.icon) }
        )

        XCTAssertEqual(icons["Connectors"], .plug)
        XCTAssertEqual(icons["Devices"], .smartphone)
        XCTAssertEqual(icons["Credentials"], .keyRound)
        XCTAssertEqual(icons["Permissions"], .hand)
        XCTAssertEqual(icons["Channels"], .chat)
        XCTAssertEqual(icons["Appearance"], .brush)
        XCTAssertEqual(icons["Browser"], .globe)
        XCTAssertEqual(icons["App lock"], .scanFace)
        XCTAssertEqual(icons["Alarms"], .alarmClock)
        XCTAssertEqual(icons["Invite"], .userPlus)
        XCTAssertEqual(icons["Data controls"], .lock)
    }

    /// A row identifier is its title, so the sheet's navigation path stays unique.
    func testRowIdentifiersAreUnique() {
        let identifiers = SettingsCatalog.rows.map(\.id)

        XCTAssertEqual(Set(identifiers).count, identifiers.count)
    }
}
