import XCTest

/// The permission steps both surfaces share (task 161): the eight policy
/// rows in catalog order, one tightening from Default to Block, the
/// engine's own answer, and the disabled loosening choices with their
/// footnote.
///
/// Every check throws through `check(_:_:)`, so the flow ends at its
/// first failure (task 476).
///
/// Every lookup is an accessibility identifier, never a label, so the same
/// steps run in Turkish and in English. The identifiers come from
/// `PermissionPolicyScreen` (`policy-row-…`, `policy-choice-menu-…`,
/// `policy-choice-…`, `policy-loosening-footnote`,
/// `policy-site-rule-…`, `policy-site-rule-remove-…`,
/// `policy-site-rules-footer`, `policy-never-ask-toggle-off`), from
/// the composer's Never ask pill (`composer-never-ask-pill`, task
/// 830) and from the iOS Settings list (`settings-row-permissions`).
@MainActor
enum PermissionFlow {

    /// The eight policy rows, in the engine's catalog order.
    static let catalogOrder = [
        "web_browsing", "desktop_control", "memory", "payment", "send", "delete",
        "system_settings", "run_commands",
    ]

    /// The screen is up: its identifier exists and the first row is there.
    static func awaitScreen(in app: XCUIApplication) throws {
        let screen = app.descendants(matching: .any)["permission-policy-settings"].firstMatch
        try check(
            screen.waitForExistence(timeout: 20),
            "the Permissions screen did not load. Accessibility tree:\n\(app.debugDescription)"
        )
        try check(
            row("web_browsing", in: app).waitForExistence(timeout: 15),
            "the first policy row did not appear"
        )
    }

    /// The eight rows exist and sit in catalog order, top to bottom.
    static func assertRows(in app: XCUIApplication) throws {
        var previous: XCUIElement?
        for id in catalogOrder {
            let element = row(id, in: app)
            try check(
                element.waitForExistence(timeout: 10),
                "no policy row '\(id)'. Accessibility tree:\n\(app.debugDescription)"
            )
            if let previous {
                try check(
                    previous.frame.midY < element.frame.midY,
                    "row '\(id)' is not below the row before it"
                )
            }
            previous = element
        }
    }

    /// The Esc-to-stop grant row is on the screen (task 695). Its grant
    /// button exists only while the Mac still needs Input Monitoring, so
    /// the flow asserts the row, never the button's presence.
    static func assertEscStopRow(in app: XCUIApplication) throws {
        let row = app.descendants(matching: .any)["permission-row-esc-stop"].firstMatch
        try check(
            row.waitForExistence(timeout: 10),
            "no Esc-to-stop row. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Opens one row's choice menu. The menu's identifier carries the
    /// current choice, so `choice` is the row's state before the tap.
    static func openMenu(_ id: String, choice: String, in app: XCUIApplication) throws {
        let menu = app.descendants(matching: .any)["policy-choice-menu-\(id)-\(choice)"].firstMatch
        try check(
            menu.waitForExistence(timeout: 15),
            "row '\(id)' does not show '\(choice)'. Accessibility tree:\n\(app.debugDescription)"
        )
        activate(menu)
    }

    /// Picks one choice in the open menu.
    static func choose(_ choice: String, in app: XCUIApplication) throws {
        let item = app.descendants(matching: .any)["policy-choice-\(choice)"].firstMatch
        try check(
            item.waitForExistence(timeout: 10),
            "the menu has no '\(choice)' choice. Accessibility tree:\n\(app.debugDescription)"
        )
        activate(item)
    }

    /// One choice in the open menu is disabled, which is how a loosening
    /// choice shows before device proof lands.
    static func assertDisabled(_ choice: String, in app: XCUIApplication) throws {
        let item = app.descendants(matching: .any)["policy-choice-\(choice)"].firstMatch
        try check(
            item.waitForExistence(timeout: 10),
            "the menu has no '\(choice)' choice. Accessibility tree:\n\(app.debugDescription)"
        )
        try check(!item.isEnabled, "'\(choice)' is enabled, but it loosens the policy")
    }

    /// The loosening footnote under the list.
    static func assertFootnote(in app: XCUIApplication) throws {
        let footnote = app.descendants(matching: .any)["policy-loosening-footnote"].firstMatch
        try check(
            footnote.waitForExistence(timeout: 10),
            "the loosening footnote is missing. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// The row's menu shows `choice` within `timeout`, so the screen took
    /// the engine's answer.
    static func awaitMenuChoice(_ id: String, choice: String, in app: XCUIApplication) throws {
        let menu = app.descendants(matching: .any)["policy-choice-menu-\(id)-\(choice)"].firstMatch
        try check(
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
        try checkEqual(snapshot.choices[category], choice, "the engine's choice for '\(category)'")
        try checkEqual(snapshot.revision, revision, "the engine's policy revision")
    }

    /// No stored per-site rule, so no rules section: a fresh engine
    /// has none, and the section only shows once one exists (task 246).
    static func assertNoSiteRules(in app: XCUIApplication) throws {
        let footer = app.descendants(matching: .any)["policy-site-rules-footer"].firstMatch
        try check(!footer.exists, "the site rules section shows with no rule stored")
    }

    /// One stored rule's row exists, with its Remove button.
    static func assertSiteRule(_ scheme: String, _ host: String, in app: XCUIApplication) throws {
        let row = app.descendants(matching: .any)["policy-site-rule-\(scheme)-\(host)"].firstMatch
        try check(
            row.waitForExistence(timeout: 10),
            "no site rule row '\(scheme)://\(host)'. Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// Taps one rule's Remove and waits for its row to leave.
    static func removeSiteRule(_ scheme: String, _ host: String, in app: XCUIApplication) throws {
        let button = app.descendants(matching: .any)[
            "policy-site-rule-remove-\(scheme)-\(host)"
        ].firstMatch
        try check(
            button.waitForExistence(timeout: 10),
            "no Remove for '\(scheme)://\(host)'. Accessibility tree:\n\(app.debugDescription)"
        )
        activate(button)
        let row = app.descendants(matching: .any)["policy-site-rule-\(scheme)-\(host)"].firstMatch
        let gone = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: row
        )
        try check(
            XCTWaiter().wait(for: [gone], timeout: 15) == .completed,
            "site rule '\(scheme)://\(host)' stayed after Remove"
        )
    }

    /// Task 830: on this phase's fresh engine Never ask is off, so
    /// the composer carries no pill. Turning it on needs device
    /// proof, which no E2E run can give, so the on state is covered
    /// by the unit tests; this pins the off state on the chat. The
    /// wait gives the policy fetch its chance to wrongly show one.
    static func assertNoNeverAskPill(in app: XCUIApplication) throws {
        let pill = app.descendants(matching: .any)["composer-never-ask-pill"].firstMatch
        try check(
            !pill.waitForExistence(timeout: 3),
            "the Never ask pill shows while the mode is off"
        )
    }

    /// Task 830: the Never ask switch stands at the top of
    /// Permissions, off on this phase's fresh engine.
    static func assertNeverAskSwitchOff(in app: XCUIApplication) throws {
        let toggle = app.descendants(matching: .any)["policy-never-ask-toggle-off"]
            .firstMatch
        try check(
            toggle.waitForExistence(timeout: 10),
            "no Never ask switch in its off state. Accessibility tree:\n\(app.debugDescription)"
        )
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
