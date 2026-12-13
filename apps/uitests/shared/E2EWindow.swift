#if os(macOS)
    import AppKit
    import XCTest

    /// Which windows the Mac app launches with, and where the main one sits
    /// on the runner's screen.
    @MainActor
    extension E2EHarness {

        /// Launch arguments that stop macOS from restoring the windows of an
        /// earlier launch.
        ///
        /// XCUITest ends the app with a kill, and the saved window state can
        /// then still list a window the test had closed. On CI run
        /// 49008014312 (PR #253) the report window came back in front of the
        /// chat and kept the keyboard focus, and a second main window stayed
        /// on "Max is not running" after the first had recovered. With this
        /// argument AppKit starts without the saved state and leaves it
        /// untouched.
        static let withoutWindowRestoration = ["-ApplePersistenceIgnoreState", "YES"]

        /// The app launched with exactly one window, the main one. A window
        /// from an earlier launch fails here by name, instead of failing a
        /// later step on keyboard focus or on another chat's text.
        static func assertOnlyMainWindow(in app: XCUIApplication) {
            let main = app.windows.matching(NSPredicate(format: "identifier BEGINSWITH 'main'")).firstMatch
            XCTAssertTrue(
                main.waitForExistence(timeout: 20),
                "no main window after launch. Accessibility tree:\n\(app.debugDescription)"
            )
            XCTAssertEqual(
                app.windows.count, 1,
                "the app launched with more than its main window. Accessibility tree:\n\(app.debugDescription)"
            )
        }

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
