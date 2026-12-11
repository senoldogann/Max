import Foundation
import Observation
import SwiftUI

/// The one place appearance settings live on this device.
///
/// Each app owns one store, puts it in the environment at its root, and
/// every screen reads `tokens` from it, so a change in Settings recolors
/// the chat, the header and the composer at once. The settings persist as
/// JSON in `UserDefaults` under `appearanceSettings`.
///
/// Builds before the appearance screen stored only the mode, as the raw
/// value of `AppearanceChoice` under `appearance`. That value is read on
/// first launch and becomes the mode, and every save writes it back, so
/// the old key (and the `-appearance` launch argument the UI tests use)
/// keeps meaning what it meant.
@MainActor
@Observable
public final class AppearanceSettingsStore {

    /// The UserDefaults key holding the settings JSON.
    public static let defaultsKey = "appearanceSettings"
    /// The pre-screen key holding only the mode's raw value.
    public static let legacyModeKey = "appearance"

    /// The current settings. Every change persists immediately.
    public var settings: AppearanceSettings {
        didSet { save() }
    }

    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        settings = Self.load(from: defaults)
    }

    /// The tokens the current settings resolve to.
    public var tokens: AppearanceTokens {
        AppearanceTokens(settings: settings)
    }

    /// The stored settings, migrating the legacy mode-only value when the
    /// JSON is not there yet. Unreadable JSON falls back to the defaults
    /// with the legacy mode, never to a crash.
    private static func load(from defaults: UserDefaults) -> AppearanceSettings {
        if let data = defaults.data(forKey: defaultsKey),
            let stored = try? JSONDecoder().decode(AppearanceSettings.self, from: data)
        {
            return stored
        }
        var migrated = AppearanceSettings()
        if let raw = defaults.string(forKey: legacyModeKey),
            let mode = AppearanceChoice(rawValue: raw)
        {
            migrated.mode = mode
        }
        return migrated
    }

    private func save() {
        if let data = try? JSONEncoder().encode(settings) {
            defaults.set(data, forKey: Self.defaultsKey)
        }
        defaults.set(settings.mode.rawValue, forKey: Self.legacyModeKey)
    }
}

extension View {
    /// Injects the appearance store into the environment. Views read it
    /// as `@Environment(AppearanceSettingsStore.self)`; components that
    /// only draw read it optionally and fall back to the default tokens
    /// where no store was injected, such as previews.
    public func appearanceSettings(_ store: AppearanceSettingsStore) -> some View {
        environment(store)
    }
}

@MainActor
extension Optional where Wrapped == AppearanceSettingsStore {
    /// The tokens of the store when one was injected, else the default
    /// look: how components that only draw read appearance.
    public var tokens: AppearanceTokens {
        self?.tokens ?? .default
    }
}
