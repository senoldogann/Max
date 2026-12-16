import SwiftUI

/// The appearance the owner picked in Settings, stored by raw value.
///
/// `.system` follows the device; `.light` and `.dark` pin Max to one side
/// of the `docs/design/color.md` tokens whatever the device does.
public enum AppearanceChoice: String, CaseIterable, Codable, Sendable {
    case system
    case light
    case dark

    /// The row and picker label for this choice.
    public var title: String {
        switch self {
        case .system: return String(localized: "System", table: "Appearance", bundle: .module)
        case .light: return String(localized: "Light", table: "Appearance", bundle: .module)
        case .dark: return String(localized: "Dark", table: "Appearance", bundle: .module)
        }
    }
}

/// The color scheme a choice forces, or nil when Max follows the system.
///
/// Previews and tests read this. The apps do not pin their windows with it:
/// `preferredColorScheme` does not reach a sheet that is already presented,
/// and nil on presented content does not hand the window back to the system
/// (task 217). The iPhone app sets its window's style from
/// `userInterfaceStyle(for:)`, the Mac app its windows' appearance from
/// `appearanceName(for:)`.
public func colorScheme(for choice: AppearanceChoice) -> ColorScheme? {
    switch choice {
    case .system: return nil
    case .light: return .light
    case .dark: return .dark
    }
}

/// The AppKit appearance name a choice pins, or nil when Max follows the
/// system.
///
/// The Mac app sets its windows' appearance from this, not with
/// `preferredColorScheme`: that one is a one-way pin on the Mac, so a switch
/// from Light back to System left the windows light while macOS was dark.
/// `NSApp.appearance` takes nil, which is what "System" means.
public func appearanceName(for choice: AppearanceChoice) -> String? {
    switch choice {
    case .system: return nil
    case .light: return "NSAppearanceNameAqua"
    case .dark: return "NSAppearanceNameDarkAqua"
    }
}
