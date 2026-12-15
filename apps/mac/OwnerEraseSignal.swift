import Foundation
import Observation

/// Tells the main window that the owner erased Max from Settings, which is
/// its own scene: the window then drops its live chat (recheck-386-r2, fix 3).
/// `count` only grows.
@MainActor
@Observable
final class OwnerEraseSignal {
    private(set) var count = 0

    func erased() {
        count += 1
    }
}
