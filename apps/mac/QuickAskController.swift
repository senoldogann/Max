import Foundation
import MaxKit
import Observation

/// The Mac app's quick-ask wiring: one shortcut, one panel, one queue of
/// questions for the main window's chat.
///
/// The controller owns the registration for the whole run of the app, so the
/// shortcut works with no window open. Settings changes the store and calls
/// `start` again, which removes the old registration first.
@MainActor
@Observable
final class QuickAskController {
    /// True while macOS holds the shortcut. A false value means another app
    /// already uses it, and Settings says so.
    private(set) var isInstalled = false

    /// Where the shortcut is stored; Settings writes it.
    let store: QuickAskShortcutStore

    /// The questions the panel sent, waiting for the main window's chat. The
    /// window opens when one arrives and takes it with `take()`.
    let pending: PendingQuickAskStore

    private let hotKey = GlobalHotKey()
    private let panel: QuickAskPanel

    /// - Parameters:
    ///   - store: the shortcut stored on this Mac.
    ///   - pending: where the panel hands its question.
    init(store: QuickAskShortcutStore, pending: PendingQuickAskStore) {
        self.store = store
        self.pending = pending
        panel = QuickAskPanel(sink: pending)
    }

    /// The shortcut in force.
    var shortcut: QuickAskShortcut {
        store.shortcut
    }

    /// Registers the current shortcut. Runs at launch and after a change.
    func start() {
        isInstalled = hotKey.install(store.shortcut) { [weak self] in
            self?.toggle()
        }
    }

    /// Opens the panel, or closes it when it is already open.
    func toggle() {
        if panel.isVisible {
            panel.hide()
        } else {
            panel.show(shortcut: store.shortcut)
        }
    }

    /// Removes the registration, for example before the app quits.
    func stop() {
        hotKey.uninstall()
        isInstalled = false
    }
}
