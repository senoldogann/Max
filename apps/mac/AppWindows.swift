import AppKit

/// Where the owner is: Max's main window, and whether it is the one taking
/// their keystrokes.
///
/// The notifiers use it to stay quiet while the owner is already looking at
/// Max, where the same news is on screen.
@MainActor
enum AppWindows {
    /// The main window: the one the root view builds, else the window that
    /// can become main, so a notifier still finds it before the window is
    /// on screen.
    static var main: NSWindow? {
        NSApp.windows.first { $0.identifier?.rawValue.contains("main") == true }
            ?? NSApp.windows.first { $0.canBecomeMain && $0.isVisible }
            ?? NSApp.windows.first { $0.canBecomeMain }
    }

    /// True while the owner's keystrokes go to Max's main window. With no
    /// main window of ours, any key window of the app counts, as an open
    /// sheet or Settings would.
    static var mainIsKey: Bool {
        if let window = main { return window.isKeyWindow }
        return NSApp.keyWindow != nil
    }
}
