import Foundation

/// One row of the settings sheet: its label and its leading outline icon.
public struct SettingsItem: Identifiable, Hashable, Sendable {
    /// The row's English name, unique across the catalog and stable in every language,
    /// so screens can route on it while `title` follows the locale.
    public let id: String
    public let title: String
    public let icon: MaxIcon

    public init(id: String, title: String, icon: MaxIcon) {
        self.id = id
        self.title = title
        self.icon = icon
    }
}

/// The settings rows that are built, in the order the sheet shows them.
///
/// Nothing unbuilt is listed: a row returns here when its screen exists.
/// The rows are data, not layout, so a test can hold the order.
public enum SettingsCatalog {

    /// The one card of the settings sheet: Devices, Permissions,
    /// Appearance, Dictation, About.
    public static let groups: [[SettingsItem]] = [
        [
            SettingsItem(id: "Devices", title: String(localized: "Devices", bundle: .module), icon: .smartphone),
            SettingsItem(id: "Permissions", title: String(localized: "Permissions", bundle: .module), icon: .hand),
            SettingsItem(id: "Appearance", title: String(localized: "Appearance", bundle: .module), icon: .brush),
            SettingsItem(id: "Dictation", title: String(localized: "Dictation", bundle: .module), icon: .microphone),
            SettingsItem(id: "About", title: String(localized: "About", bundle: .module), icon: .info),
        ],
    ]

    public static let skillsItem = SettingsItem(
        id: "Skills", title: String(localized: "Skills", bundle: .module), icon: .listChecks
    )

    /// Both apps opt in only after the current compatible engine advertises the feature.
    public static func groups(supportsSkills: Bool) -> [[SettingsItem]] {
        supportsSkills ? groups + [[skillsItem]] : groups
    }

    /// Every row, in the order the sheet shows them.
    public static var rows: [SettingsItem] {
        groups.flatMap { $0 }
    }
}
