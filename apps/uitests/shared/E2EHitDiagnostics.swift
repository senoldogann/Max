#if os(macOS)
    import AppKit
    import XCTest

    /// Evidence for a Mac click XCTest refuses as "not hittable": the log of
    /// such a failure names only the element's frame, not where the window
    /// and the screen are or what lies at the point it tried to click.
    ///
    /// Found on CI run 48939166913 (PR #253): after maxd came back, the
    /// composer sat at y = 941–990 while the main window had been
    /// {{0, 31}, {1024, 674}} on the 1024-point-wide runner screen, so the
    /// control was below the visible area, and the log could not say whether
    /// the window had grown or its content had overflowed it.
    @MainActor
    enum E2EHitDiagnostics {

        /// Prints and attaches the element's, its windows' and the screen's
        /// frames and the element under its hit point, when `element` exists
        /// but is not hittable right now. It does not click, wait or retry,
        /// so the click that follows passes or fails as it would without it.
        static func reportIfNotHittable(_ element: XCUIElement) {
            guard element.exists, !element.isHittable else { return }
            let report = describe(element, in: XCUIApplication())
            print(report)
            XCTContext.runActivity(named: "Not hittable: '\(element.identifier)'") { activity in
                let attachment = XCTAttachment(string: report)
                attachment.name = "not-hittable"
                attachment.lifetime = .keepAlways
                activity.add(attachment)
            }
        }

        /// The report's text, in XCUITest's screen coordinates (origin at
        /// the top left of the main display).
        private static func describe(_ element: XCUIElement, in app: XCUIApplication) -> String {
            let frame = element.frame
            let point = CGPoint(x: frame.midX, y: frame.midY)
            var lines = [
                "E2E not hittable: '\(element.identifier)' frame \(frame), hit point \(point)",
                "E2E screen: \(screenDescription())",
            ]
            do {
                let root = try app.snapshot()
                for window in root.children where window.elementType == .window {
                    lines.append("E2E window '\(window.identifier)': \(window.frame)")
                }
                lines.append("E2E at hit point: \(topmost(at: point, in: root).map(summary) ?? "nothing")")
            } catch {
                lines.append("E2E app snapshot failed: \(error)")
            }
            return lines.joined(separator: "\n")
        }

        /// The main display's frame and visible frame (without the menu bar
        /// and the Dock), flipped into XCUITest's top-left coordinates.
        private static func screenDescription() -> String {
            guard let main = NSScreen.screens.first else { return "no screen" }
            let height = main.frame.height
            let visible = main.visibleFrame
            let flipped = CGRect(
                x: visible.minX, y: height - visible.maxY, width: visible.width, height: visible.height
            )
            return "frame \(main.frame), visible \(flipped)"
        }

        /// The deepest element whose frame holds `point`, taking the last
        /// such child at each level, the one drawn on top.
        private static func topmost(at point: CGPoint, in node: XCUIElementSnapshot) -> XCUIElementSnapshot? {
            guard node.frame.contains(point) else { return nil }
            for child in node.children.reversed() {
                if let hit = topmost(at: point, in: child) { return hit }
            }
            return node
        }

        private static func summary(_ node: XCUIElementSnapshot) -> String {
            "type \(node.elementType.rawValue), identifier '\(node.identifier)', label '\(node.label)', "
                + "frame \(node.frame)"
        }
    }
#endif
