import XCTest

/// The small polling waits of the pairing and settings flows.
extension MaxMacPairingUITests {

    /// Polls until `element` is enabled, so the panel's one-second arm
    /// delay cannot swallow a click meant for the previous device.
    @MainActor
    func waitForEnabled(_ element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if element.isEnabled {
                return
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTFail("element '\(element.label)' never became enabled")
    }

    /// Polls until the segment is the chosen one. A macOS segmented control
    /// exposes each segment as a radio button whose value is 1 when chosen;
    /// a plain button reports it through `isSelected`.
    @MainActor
    func waitForSelected(_ element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let value = element.value as? NSNumber, element.elementType == .radioButton {
                if value.intValue == 1 { return }
            } else if element.isSelected {
                return
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTFail("'\(element.label)' was not selected after the tap:\n\(element.debugDescription)")
    }

    /// Polls until `element` is gone, so a panel or row that lingers fails
    /// instead of passing on a stale query.
    @MainActor
    func waitForDisappearance(of element: XCUIElement, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if !element.exists {
                return
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        XCTFail("element '\(element.label)' was still on screen after \(timeout)s")
    }
}
