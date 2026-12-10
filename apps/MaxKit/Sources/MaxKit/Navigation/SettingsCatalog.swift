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

/// The settings groups of `docs/design.md`, in the order of the reference screens.
///
/// The groups are data, not layout, so a test can hold the order the reference shows.
public enum SettingsCatalog {

    /// The three cards of the settings sheet, top to bottom.
    public static let groups: [[SettingsItem]] = [
        [
            SettingsItem(id: "Connectors", title: String(localized: "Connectors", bundle: .module), icon: .plug),
            SettingsItem(id: "Devices", title: String(localized: "Devices", bundle: .module), icon: .smartphone),
            SettingsItem(id: "Wallet", title: String(localized: "Wallet", bundle: .module), icon: .wallet),
            SettingsItem(id: "Credentials", title: String(localized: "Credentials", bundle: .module), icon: .keyRound),
            SettingsItem(id: "Permissions", title: String(localized: "Permissions", bundle: .module), icon: .hand),
            SettingsItem(id: "Channels", title: String(localized: "Channels", bundle: .module), icon: .chat),
        ],
        [
            SettingsItem(id: "Notifications", title: String(localized: "Notifications", bundle: .module), icon: .bell),
            SettingsItem(id: "Appearance", title: String(localized: "Appearance", bundle: .module), icon: .brush),
            SettingsItem(id: "Browser", title: String(localized: "Browser", bundle: .module), icon: .globe),
            SettingsItem(id: "App lock", title: String(localized: "App lock", bundle: .module), icon: .scanFace),
            SettingsItem(id: "Alarms", title: String(localized: "Alarms", bundle: .module), icon: .alarmClock),
        ],
        [
            SettingsItem(id: "Invite", title: String(localized: "Invite", bundle: .module), icon: .userPlus),
            SettingsItem(id: "Data controls", title: String(localized: "Data controls", bundle: .module), icon: .lock),
        ],
    ]

    /// Every row, in the order the sheet shows them.
    public static var rows: [SettingsItem] {
        groups.flatMap { $0 }
    }
}
