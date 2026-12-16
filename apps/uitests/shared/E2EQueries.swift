import XCTest

/// Assertions on elements the tests find by accessibility identifier,
/// shared by the Mac and iOS suites.
@MainActor
extension E2EHarness {

    /// The element with `identifier` appears.
    static func assertExists(_ identifier: String, in app: XCUIApplication) {
        XCTAssertTrue(
            element(identifier, in: app).waitForExistence(timeout: 20),
            "'\(identifier)' did not appear. Accessibility tree:\n" + app.debugDescription
        )
    }

    /// Identity cards stay compact at the runner's default text size, remain
    /// tappable and still open the intended document (task 594).
    static func assertCompactMemoryCards(in app: XCUIApplication) {
        for file in ["soul", "memory"] {
            let card = app.buttons["memory-card-\(file)"].firstMatch
            XCTAssertTrue(card.waitForExistence(timeout: 10))
            XCTAssertGreaterThanOrEqual(card.frame.height, 44)
            XCTAssertLessThanOrEqual(card.frame.height, 100)
            XCTAssertTrue(card.isHittable)
        }
        activate(app.buttons["memory-card-memory"].firstMatch)
        assertExists("memory-viewer-memory", in: app)
    }

    /// The open memory viewer offers Edit once (task 905, owner report
    /// 42f791dd): the visible Edit button exists, and opening the more
    /// menu adds Reload and no second Edit. The menu item is caught by
    /// label equality with the Edit button, never by a written word, so
    /// the count of elements carrying that label must not grow when the
    /// menu opens. Reload is tapped to close the menu again, which also
    /// proves it works.
    static func assertMemoryViewerOffersEditOnce(in app: XCUIApplication) {
        let edit = app.buttons["memory-viewer-edit"].firstMatch
        XCTAssertTrue(
            edit.waitForExistence(timeout: 10),
            "no Edit button in the memory viewer. Accessibility tree:\n" + app.debugDescription
        )
        let enabled = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isEnabled == true"), object: edit
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [enabled], timeout: 20), .completed,
            "the Edit button never enabled; the document did not load"
        )
        XCTAssertTrue(edit.isHittable, "the Edit button is not hittable")
        XCTAssertFalse(edit.label.isEmpty, "the Edit button has no label")
        let edits = app.descendants(matching: .any)
            .matching(NSPredicate(format: "label == %@", edit.label))
        let beforeMenu = edits.count
        let more = app.buttons["memory-viewer-more"].firstMatch
        XCTAssertTrue(more.waitForExistence(timeout: 5), "no more menu in the memory viewer")
        activate(more)
        let reload = element("memory-viewer-reload", in: app)
        XCTAssertTrue(
            reload.waitForExistence(timeout: 10),
            "the more menu has no Reload. Accessibility tree:\n" + app.debugDescription
        )
        XCTAssertEqual(
            edits.count, beforeMenu,
            "the more menu offers Edit a second time. Accessibility tree:\n" + app.debugDescription
        )
        activate(reload)
        XCTAssertTrue(
            reload.waitForNonExistence(timeout: 10), "the more menu stayed open after Reload"
        )
    }

    /// A one-line failure (`MaxInlineError`) appears and says `text`: the
    /// owner-facing sentence, not the raw diagnostic.
    static func assertInlineError(_ text: String, in app: XCUIApplication) {
        let message = element(ID.inlineErrorMessage, in: app)
        XCTAssertTrue(
            message.waitForExistence(timeout: 20),
            "no inline error. Accessibility tree:\n" + app.debugDescription
        )
        let shown = displayedText(of: message)
        XCTAssertTrue(shown.contains(text), "the inline error says '\(shown)', not '\(text)'")
    }

    /// An approval card is up and its title names every one of `parts`,
    /// the fixture's arguments the title is worded from.
    static func assertApprovalCardTitle(naming parts: [String], in app: XCUIApplication) {
        let title = element(ID.approvalCardTitle, in: app)
        XCTAssertTrue(
            title.waitForExistence(timeout: 15),
            "no approval card. Accessibility tree:\n\(app.debugDescription)"
        )
        let text = displayedText(of: title)
        for part in parts {
            XCTAssertTrue(text.contains(part), "the approval card title '\(text)' does not name '\(part)'")
        }
    }

    /// The one idea a fresh maxd offers before any refresh: the built-in
    /// morning summary starter (engine `IdeaGeneration.offer_routine`, run by
    /// the scheduler's first pass when maxd starts, long before the app
    /// opens Ideas). Its words follow the engine host's locale, so it is
    /// found as the only idea row. A hidden starter is never offered again:
    /// `IdeaStore.offer` skips an idea that is open or dismissed.
    static func onlyStarterIdea(in app: XCUIApplication) -> XCUIElement {
        let rows = app.buttons.matching(identifier: ID.ideaRow)
        XCTAssertTrue(
            rows.firstMatch.waitForExistence(timeout: 20),
            "the built-in starter idea was not offered. Accessibility tree:\n" + app.debugDescription
        )
        XCTAssertEqual(
            rows.count, 1,
            "a fresh maxd should offer only the starter idea. Accessibility tree:\n" + app.debugDescription
        )
        return rows.firstMatch
    }

    /// One generated idea uses its emoji; ideas without one keep the Lucide icon.
    /// The glyph itself is decorative, so the identifiers belong to the row
    /// containers and the original compose buttons remain their children.
    static func assertIdeaGlyphs(in app: XCUIApplication) {
        for identifier in ["idea-row-emoji", "idea-row-icon"] {
            let row = element(identifier, in: app)
            XCTAssertTrue(row.waitForExistence(timeout: 15), "No row with \(identifier)")
            XCTAssertTrue(row.buttons[ID.ideaRow].exists, "The compose button is missing")
        }
    }

    /// The idea row titled `title`, a fixture title: the row is one button
    /// labelled with the title and the why.
    static func ideaRow(_ title: String, in app: XCUIApplication) -> XCUIElement {
        let row = app.buttons.matching(identifier: ID.ideaRow)
            .matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "idea row '\(title)' not found")
        return row
    }

    /// The read-only history line says, in the Turkish the tests launch in,
    /// that Max cannot be reached (MaxKit "Can’t reach Max on your Mac. …").
    /// The line is found by identifier; this reads the words the owner sees.
    static func assertSaysNotReachable(_ line: XCUIElement) throws {
        let words = "Max\u{2019}e ulaşılamıyor"
        let shown = displayedText(of: line)
        try check(shown.contains(words), "the offline line says '\(shown)', not '\(words)'")
    }

    /// What a text element shows: a Mac text carries its string as the
    /// value and an iOS one as the label, so both are read.
    static func displayedText(of element: XCUIElement) -> String {
        element.label + " " + (element.value as? String ?? "")
    }
}
