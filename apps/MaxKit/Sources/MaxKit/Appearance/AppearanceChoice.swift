import SwiftUI

/// The appearance the owner picked in Settings, stored by raw value.
///
/// `.system` follows the device; `.light` and `.dark` pin Max to one side
/// of the `docs/design.md` tokens whatever the device does.
public enum AppearanceChoice: String, CaseIterable, Codable, Sendable {
    case system
    case light
    case dark

    /// The row and picker label for this choice.
    public var title: String {
        switch self {
        case .system: return String(localized: "System", bundle: .module)
        case .light: return String(localized: "Light", bundle: .module)
        case .dark: return String(localized: "Dark", bundle: .module)
        }
    }

    /// The leading icon for this choice in the appearance settings.
    public var icon: MaxIcon {
        switch self {
        case .system: return .monitor
        case .light: return .sun
        case .dark: return .moon
        }
    }
}

/// The color scheme a choice forces, or nil when Max follows the system.
///
/// The root of each app applies this with `preferredColorScheme`, so nil
/// leaves the window on the device's own appearance.
public func colorScheme(for choice: AppearanceChoice) -> ColorScheme? {
    switch choice {
    case .system: return nil
    case .light: return .light
    case .dark: return .dark
    }
}
