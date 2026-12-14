import AppKit
import Carbon
import Combine
import MaxKit
import SwiftUI

/// Opens a window only after AppKit has delivered the launch reason.
@MainActor
final class MacLaunchDelegate: NSObject, NSApplicationDelegate, ObservableObject {
    @Published private(set) var hasMainWindowRequest = false
    @Published private(set) var didFinishLaunching = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let event = NSAppleEventManager.shared().currentAppleEvent
        let launchOption = event?.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue
        if MacWindowLaunch.showsMainWindow(eventID: event?.eventID, launchOption: launchOption) {
            hasMainWindowRequest = true
        } else {
            NSApp.setActivationPolicy(.accessory)
        }
        didFinishLaunching = true
    }

    func applicationWillTerminate(_ notification: Notification) {
        DiagnosticsLog.shared.writeSnapshotAndWait(timeout: .seconds(2))
    }

    func applicationShouldHandleReopen(
        _ sender: NSApplication, hasVisibleWindows: Bool
    ) -> Bool {
        // Bring an existing visible window forward normally; explicitly
        // open the suppressed main scene when the owner reopens a menu-bar launch.
        if hasVisibleWindows { return true }
        hasMainWindowRequest = true
        return false
    }

    func takeMainWindowRequest() -> Bool {
        guard hasMainWindowRequest else { return false }
        hasMainWindowRequest = false
        return true
    }
}

extension OpenWindowAction {
    @MainActor
    func openMaxMainWindow() {
        NSApp.setActivationPolicy(.regular)
        self(id: "main")
        NSApp.activate()
    }
}
