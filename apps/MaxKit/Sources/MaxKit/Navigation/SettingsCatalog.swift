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
            SettingsItem(title: "Connectors", icon: .plug),
            SettingsItem(title: "Devices", icon: .smartphone),
            SettingsItem(title: "Wallet", icon: .wallet),
            SettingsItem(title: "Credentials", icon: .keyRound),
            SettingsItem(title: "Permissions", icon: .hand),
            SettingsItem(title: "Channels", icon: .chat),
        ],
        [
            SettingsItem(title: "Notifications", icon: .bell),
            SettingsItem(title: "Appearance", icon: .brush),
            SettingsItem(title: "Browser", icon: .globe),
            SettingsItem(title: "App lock", icon: .scanFace),
            SettingsItem(title: "Alarms", icon: .alarmClock),
        ],
        [
            SettingsItem(title: "Invite", icon: .userPlus),
            SettingsItem(title: "Data controls", icon: .lock),
        ],
    ]

    /// Every row, in the order the sheet shows them.
    public static var rows: [SettingsItem] {
        groups.flatMap { $0 }
    }
}
