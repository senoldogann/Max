import AppKit
import XCTest

/// The settings card of `docs/mac-design.md` step 7 (task 268): `⌘,`
/// opens the modal card over the window, mode and theme picks recolor
/// the window behind it, and `Esc` closes it. The recolor is read off
/// the window's own screenshot luminance, light against dark, because
/// no accessibility value carries a color; the picks themselves assert
/// on identifiers and the selected trait, never on words.
final class MaxMacSettingsCardUITests: XCTestCase {

    @MainActor
    func testCommandCommaOpensModeAndThemeRecolorAndEscapeCloses() throws {
        continueAfterFailure = false
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let card = app.descendants(matching: .any)["settings-card"].firstMatch
        XCTAssertFalse(card.exists, "the card starts closed")

        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(card.waitForExistence(timeout: 10), "⌘, did not open the card")
        selectSection("appearance", in: app)

        // Light first, whatever an earlier run stored: the window is
        // bright, then Dark makes the same window dark.
        pick("appearance-mode-light", in: app)
        XCTAssertGreaterThan(windowLuminance(app), 0.55, "Light did not brighten the window")
        // The custom bubble color picker (task 906) sits under the
        // swatches; its identifier is the contract, not its words.
        XCTAssertTrue(
            app.descendants(matching: .any)["appearance-bubble-color-picker"]
                .firstMatch.waitForExistence(timeout: 10),
            "no custom bubble color picker"
        )
        pick("appearance-theme-blue", in: app)
        pick("appearance-mode-dark", in: app)
        XCTAssertLessThan(windowLuminance(app), 0.35, "Dark did not darken the window")

        // System after a pin hands the window back to macOS (task 217
        // item 1); its luminance is the host's, so only the pick is
        // asserted here. Light and the ink theme restore the defaults
        // this test found no claim on.
        pick("appearance-mode-system", in: app)
        pick("appearance-mode-light", in: app)
        pick("appearance-theme-ink", in: app)

        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(card.waitForNonExistence(timeout: 10), "Esc did not close the card")

        // The rail icon reopens it and the close x closes it.
        try E2EHarness.openSettings(in: app)
        XCTAssertTrue(card.waitForExistence(timeout: 10), "the rail icon did not reopen the card")
        let close = app.buttons["settings-close"].firstMatch
        XCTAssertTrue(close.waitForExistence(timeout: 5))
        E2EHarness.activate(close)
        XCTAssertTrue(card.waitForNonExistence(timeout: 10), "the x did not close the card")
    }

    @MainActor
    private func selectSection(_ section: String, in app: XCUIApplication) {
        let row = app.descendants(matching: .any)["settings-section-\(section)"].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "no '\(section)' section row")
        E2EHarness.activate(row)
        XCTAssertTrue(
            app.descendants(matching: .any)["appearance-settings"]
                .waitForExistence(timeout: 10),
            "the Appearance section did not show"
        )
    }

    /// Picks one mode segment or theme dot and waits for its selected
    /// trait, which the control sets from the store's own value.
    @MainActor
    private func pick(_ identifier: String, in app: XCUIApplication) {
        let control = app.descendants(matching: .any)[identifier].firstMatch
        XCTAssertTrue(control.waitForExistence(timeout: 10), "no '\(identifier)' control")
        E2EHarness.activate(control)
        let selected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isSelected == true"), object: control
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [selected], timeout: 10), .completed,
            "'\(identifier)' did not become the selected pick"
        )
    }

    /// The mean luminance of the main window's screenshot, 0 black to
    /// 1 white, sampled on a grid so one bright control cannot carry it.
    @MainActor
    private func windowLuminance(_ app: XCUIApplication) -> Double {
        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 10))
        let image = window.screenshot().image
        guard let tiff = image.tiffRepresentation,
            let bitmap = NSBitmapImageRep(data: tiff)
        else {
            XCTFail("the window screenshot could not be read")
            return 0
        }
        var total = 0.0
        var samples = 0
        for x in stride(from: 0, to: bitmap.pixelsWide, by: 16) {
            for y in stride(from: 0, to: bitmap.pixelsHigh, by: 16) {
                guard let color = bitmap.colorAt(x: x, y: y) else { continue }
                total += 0.2126 * Double(color.redComponent)
                    + 0.7152 * Double(color.greenComponent)
                    + 0.0722 * Double(color.blueComponent)
                samples += 1
            }
        }
        XCTAssertGreaterThan(samples, 0, "the window screenshot had no pixels")
        return samples == 0 ? 0 : total / Double(samples)
    }
}
