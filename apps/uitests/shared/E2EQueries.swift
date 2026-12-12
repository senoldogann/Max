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

    /// What a text element shows: a Mac text carries its string as the
    /// value and an iOS one as the label, so both are read.
    static func displayedText(of element: XCUIElement) -> String {
        element.label + " " + (element.value as? String ?? "")
    }
}
