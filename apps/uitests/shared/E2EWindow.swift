#if os(macOS)
    import AppKit
    import XCTest

    /// Where the Mac app's main window sits on the runner's screen.
    @MainActor
    extension E2EHarness {

        /// The main window lies inside the main display's visible frame (no
        /// part under the Dock or past the bottom), so every control in it
        /// can be clicked.
        ///
        /// Found on CI run 48966734928 (PR #253): after the offline line or
        /// the "Max is not running" screen, the main window was
        /// (0, 31, 1024, 966) and (0, 31, 1024, 984) on a screen whose
        /// visible frame is (0, 31, 1024, 677), and the composer below it
        /// could not be clicked.
        static func assertMainWindowOnScreen(in app: XCUIApplication) {
            let window = app.windows.matching(NSPredicate(format: "identifier BEGINSWITH 'main'")).firstMatch
            XCTAssertTrue(window.waitForExistence(timeout: 10), "no main window")
            let visible = visibleScreenFrame()
            XCTAssertTrue(
                visible.contains(window.frame),
                "main window \(window.frame) is not inside the screen's visible frame \(visible)"
            )
        }

        /// The main display's visible frame (without the menu bar and the
        /// Dock) in XCUITest's coordinates, whose origin is the display's
        /// top left.
        private static func visibleScreenFrame() -> CGRect {
            guard let main = NSScreen.screens.first else {
                XCTFail("the test runner sees no screen")
                return .null
            }
            let visible = main.visibleFrame
            return CGRect(
                x: visible.minX, y: main.frame.height - visible.maxY,
                width: visible.width, height: visible.height
            )
        }
    }
#endif
