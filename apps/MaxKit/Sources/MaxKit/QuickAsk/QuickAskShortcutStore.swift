import Foundation
import Observation

/// The one place the quick-ask shortcut lives on this Mac.
///
/// The shortcut persists as JSON in `UserDefaults` under `quickAskShortcut`.
/// A value that cannot be a shortcut, or that does not decode, falls back to
/// the standard one instead of leaving the owner without a panel.
@MainActor
@Observable
public final class QuickAskShortcutStore {
    /// The UserDefaults key holding the shortcut JSON.
    public static let defaultsKey = "quickAskShortcut"

    /// The current shortcut. Every change persists immediately.
    public var shortcut: QuickAskShortcut {
        didSet { save() }
    }

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        shortcut = Self.load(from: defaults)
    }

    /// The stored shortcut, or the standard one when nothing is stored or
    /// what is stored is not a shortcut.
    public static func load(from defaults: UserDefaults) -> QuickAskShortcut {
        guard
            let data = defaults.data(forKey: defaultsKey),
            let stored = try? JSONDecoder().decode(QuickAskShortcut.self, from: data)
        else {
            return .standard
        }
        return stored
    }

    /// Puts the standard shortcut back.
    public func reset() {
        shortcut = .standard
    }

    private func save() {
        guard let data = try? JSONEncoder().encode(shortcut) else { return }
        defaults.set(data, forKey: Self.defaultsKey)
    }
}
