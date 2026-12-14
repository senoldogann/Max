import Foundation
import Observation
import SwiftUI

/// The one place appearance settings live on this device.
///
/// Each app owns one store, puts it in the environment at its root, and
/// every screen reads `tokens` from it, so a change in Settings recolors
/// the chat, the header and the composer at once.
///
/// There is one stored copy: JSON in `UserDefaults` under
/// `appearanceSettings`. Builds before the appearance screen stored only
/// the mode, as the raw value of `AppearanceChoice` under `appearance`;
/// that key is read for an install that has no JSON yet, becomes part of
/// the JSON, and is never written again.
///
/// A `-appearance <mode>` launch argument (the one the UI tests pass)
/// pins the mode for that launch alone: it is applied over whatever
/// storage holds, including stored JSON, and never reaches storage. Picking
/// a mode in Settings ends its say, so that pick is the stored one.
@MainActor
@Observable
public final class AppearanceSettingsStore {

    /// The UserDefaults key holding the settings JSON: the one stored copy.
    public static let defaultsKey = "appearanceSettings"
    /// The pre-screen key holding only the mode's raw value. Read to
    /// migrate an install without JSON; never written.
    public static let legacyModeKey = "appearance"
    /// The launch argument that pins the mode: `-appearance dark`.
    public static let modeLaunchArgument = "-appearance"

    /// The settings in effect. Every change persists them, except the mode
    /// the launch argument pins.
    public var settings: AppearanceSettings {
        didSet {
            // Picking a mode in Settings ends the launch argument's say.
            if settings.mode != oldValue.mode { launchOverride = nil }
            save()
        }
    }

    private let defaults: UserDefaults
    /// The mode the launch argument pinned, nil once the mode changes here.
    private var launchOverride: AppearanceChoice?
    /// The mode storage held when this launch began.
    private let storedMode: AppearanceChoice

    /// The store for this launch and the app's own defaults.
    public convenience init() {
        self.init(defaults: .standard, arguments: ProcessInfo.processInfo.arguments)
    }

    /// The store for the given defaults and the arguments of a launch,
    /// which the tests pass instead of this process's own.
    public init(defaults: UserDefaults, arguments: [String]) {
        let override = Self.launchMode(in: arguments)
        let stored = Self.load(from: defaults, launchMode: override)
        self.defaults = defaults
        launchOverride = override
        storedMode = stored.mode
        var launched = stored
        if let override { launched.mode = override }
        settings = launched
    }

    /// The tokens the current settings resolve to.
    public var tokens: AppearanceTokens {
        AppearanceTokens(settings: settings)
    }

    // MARK: - Storage

    /// The mode a `-appearance <raw>` launch argument pins, or nil when this
    /// launch passes none or passes a value that is not a mode.
    static func launchMode(in arguments: [String]) -> AppearanceChoice? {
        guard let flag = arguments.firstIndex(of: modeLaunchArgument) else { return nil }
        let value = arguments.index(after: flag)
        guard value < arguments.endIndex else { return nil }
        return AppearanceChoice(rawValue: arguments[value])
    }

    /// The settings storage holds: the JSON when it decodes, else the
    /// mode-only value of an older build, else the defaults. Unreadable
    /// JSON falls back to the defaults, never to a crash.
    static func load(
        from defaults: UserDefaults, launchMode: AppearanceChoice?
    ) -> AppearanceSettings {
        if let data = defaults.data(forKey: defaultsKey),
            let stored = try? JSONDecoder().decode(AppearanceSettings.self, from: data)
        {
            return stored
        }
        var migrated = AppearanceSettings()
        // A launch argument shadows the mode-only key for this launch, so
        // with one there is no stored value to migrate from.
        if launchMode == nil,
            let raw = defaults.string(forKey: legacyModeKey),
            let mode = AppearanceChoice(rawValue: raw)
        {
            migrated.mode = mode
        }
        return migrated
    }

    private func save() {
        let stored = Self.storedValue(
            of: settings, launchMode: launchOverride, storedMode: storedMode
        )
        guard let data = try? JSONEncoder().encode(stored) else { return }
        defaults.set(data, forKey: Self.defaultsKey)
    }

    /// The value storage keeps: while the launch argument's mode is the one
    /// in effect, the stored mode is written in its place, so launching with
    /// `-appearance` never changes what is stored.
    static func storedValue(
        of settings: AppearanceSettings,
        launchMode: AppearanceChoice?,
        storedMode: AppearanceChoice
    ) -> AppearanceSettings {
        guard let launchMode, settings.mode == launchMode else { return settings }
        var stored = settings
        stored.mode = storedMode
        return stored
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
