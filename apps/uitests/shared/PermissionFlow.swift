import XCTest

/// The permission steps both surfaces share (task 161): the seven policy
/// rows in catalog order, the three coming-soon rows, one tightening from
/// Default to Block, the engine's own answer, and the disabled loosening
/// choices with their footnote.
///
/// Every lookup is an accessibility identifier, never a label, so the same
/// steps run in Turkish and in English. The identifiers come from
/// `PermissionPolicyScreen` (`policy-row-…`, `policy-choice-menu-…`,
/// `policy-choice-…`, `policy-coming-soon-…`, `policy-loosening-footnote`)
/// and from the iOS Settings list (`settings-row-permissions`).
@MainActor
enum PermissionFlow {

    /// The seven policy rows, in the engine's catalog order.
    static let catalogOrder = [
        "web_browsing", "desktop_control", "memory", "payment", "send", "delete",
        "system_settings",
    ]

    /// The rows that have no policy ID yet.
    static let comingSoon = ["files", "messages", "connectors"]

    /// The screen is up: its identifier exists and the first row is there.
    static func awaitScreen(in app: XCUIApplication) {
        let screen = app.descendants(matching: .any)["permission-policy-settings"].firstMatch
        XCTAssertTrue(
            screen.waitForExistence(timeout: 20),
            "the Permissions screen did not load. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertTrue(
            row("web_browsing", in: app).waitForExistence(timeout: 15),
            "the first policy row did not appear"
        )
    }

    /// The seven rows exist and sit in catalog order, top to bottom.
    static func assertRows(in app: XCUIApplication) {
        var previous: XCUIElement?
        for id in catalogOrder {
            let element = row(id, in: app)
            XCTAssertTrue(
                element.waitForExistence(timeout: 10),
                "no policy row '\(id)'. Accessibility tree:\n\(app.debugDescription)"
            )
            if let previous {
                XCTAssertLessThan(
                    previous.frame.midY, element.frame.midY,
                    "row '\(id)' is not below the row before it"
                )
            }
            previous = element
        }
    }

    /// The three grey coming-soon rows exist, under the seven.
    static func assertComingSoon(in app: XCUIApplication) {
        let lastPolicy = row("system_settings", in: app)
        for area in comingSoon {
            let element = app.descendants(matching: .any)["policy-coming-soon-\(area)"].firstMatch
            XCTAssertTrue(
                element.waitForExistence(timeout: 10),
                "no coming-soon row '\(area)'. Accessibility tree:\n\(app.debugDescription)"
            )
            XCTAssertGreaterThan(
                element.frame.midY, lastPolicy.frame.midY,
                "coming-soon row '\(area)' is not under the policy rows"
            )
        }
    }

    /// Opens one row's choice menu. The menu's identifier carries the
    /// current choice, so `choice` is the row's state before the tap.
    static func openMenu(_ id: String, choice: String, in app: XCUIApplication) {
        let menu = app.descendants(matching: .any)["policy-choice-menu-\(id)-\(choice)"].firstMatch
        XCTAssertTrue(
            menu.waitForExistence(timeout: 15),
            "row '\(id)' does not show '\(choice)'. Accessibility tree:\n\(app.debugDescription)"
        )
        activate(menu)
    }

    /// Picks one choice in the open menu.
    static func choose(_ choice: String, in app: XCUIApplication) {
        let item = app.descendants(matching: .any)["policy-choice-\(choice)"].firstMatch
        XCTAssertTrue(
            item.waitForExistence(timeout: 10),
            "the menu has no '\(choice)' choice. Accessibility tree:\n\(app.debugDescription)"
        )
        activate(item)
    }

    /// One choice in the open menu is disabled, which is how a loosening
    /// choice shows before device proof lands.
    static func assertDisabled(_ choice: String, in app: XCUIApplication) {
        let item = app.descendants(matching: .any)["policy-choice-\(choice)"].firstMatch
        XCTAssertTrue(
            item.waitForExistence(timeout: 10),
            "the menu has no '\(choice)' choice. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(item.isEnabled, "'\(choice)' is enabled, but it loosens the policy")
    }

    /// The loosening footnote under the list.
    static func assertFootnote(in app: XCUIApplication) {
        let footnote = app.descendants(matching: .any)["policy-loosening-footnote"].firstMatch
        XCTAssertTrue(
            footnote.waitForExistence(timeout: 10),
            "the loosening footnote is missing. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// The row's menu shows `choice` within `timeout`, so the screen took
    /// the engine's answer.
    static func awaitMenuChoice(_ id: String, choice: String, in app: XCUIApplication) {
        let menu = app.descendants(matching: .any)["policy-choice-menu-\(id)-\(choice)"].firstMatch
        XCTAssertTrue(
            menu.waitForExistence(timeout: 15),
            "row '\(id)' never showed '\(choice)'. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// The engine itself reports `choice` for `category` at `revision`.
    static func assertEngine(
        _ choice: String, for category: String, revision: Int
    ) async throws {
        let snapshot = try await PolicyAPI.awaitChoice(
            choice, for: category, revision: revision, timeout: 15
        )
        XCTAssertEqual(snapshot.choices[category], choice)
        XCTAssertEqual(snapshot.revision, revision)
    }

    /// The row element, by its identifier.
    static func row(_ id: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["policy-row-\(id)"].firstMatch
    }

    /// Clicks on macOS, taps on iOS: the one interaction that differs.
    static func activate(_ element: XCUIElement) {
        #if os(macOS)
            element.click()
        #else
            element.tap()
        #endif
    }
}
