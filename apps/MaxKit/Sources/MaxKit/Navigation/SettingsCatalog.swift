import Foundation

/// One row of the settings sheet: its label and its leading outline icon.
public struct SettingsItem: Identifiable, Hashable, Sendable {
    public let title: String
    public let icon: MaxIcon

    /// The row's title, which is unique across the catalog.
    public var id: String { title }

    public init(title: String, icon: MaxIcon) {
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
            SettingsItem(title: String(localized: "Connectors", bundle: .module), icon: .plug),
            SettingsItem(title: String(localized: "Devices", bundle: .module), icon: .smartphone),
            SettingsItem(title: String(localized: "Wallet", bundle: .module), icon: .wallet),
            SettingsItem(title: String(localized: "Credentials", bundle: .module), icon: .keyRound),
            SettingsItem(title: String(localized: "Permissions", bundle: .module), icon: .hand),
            SettingsItem(title: String(localized: "Channels", bundle: .module), icon: .chat),
        ],
        [
            SettingsItem(title: String(localized: "Notifications", bundle: .module), icon: .bell),
            SettingsItem(title: String(localized: "Appearance", bundle: .module), icon: .brush),
            SettingsItem(title: String(localized: "Browser", bundle: .module), icon: .globe),
            SettingsItem(title: String(localized: "App lock", bundle: .module), icon: .scanFace),
            SettingsItem(title: String(localized: "Alarms", bundle: .module), icon: .alarmClock),
        ],
        [
            SettingsItem(title: String(localized: "Invite", bundle: .module), icon: .userPlus),
            SettingsItem(title: String(localized: "Data controls", bundle: .module), icon: .lock),
        ],
    ]

    /// Every row, in the order the sheet shows them.
    public static var rows: [SettingsItem] {
        groups.flatMap { $0 }
    }
}
