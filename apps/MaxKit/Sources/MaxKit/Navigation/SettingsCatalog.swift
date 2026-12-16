import Foundation

/// One row of the settings sheet: its label and its leading outline icon.
public struct SettingsItem: Identifiable, Hashable, Sendable {
    /// The row's English name, unique across the catalog and stable in every language,
    /// so screens can route on it while `title` follows the locale.
    public let id: String
    public let title: String
    public let icon: MaxIcon
    /// The optional engine route family the row's screen calls, when it calls one.
    /// The sheet lists such a row only for an engine that lists the feature, so a
    /// Mac whose Max has not updated yet offers no action that would be refused.
    public let feature: EngineFeature?

    /// A row whose screen needs no optional engine route: every engine has it.
    public init(id: String, title: String, icon: MaxIcon) {
        self.init(id: id, title: title, icon: icon, feature: nil)
    }

    public init(id: String, title: String, icon: MaxIcon, feature: EngineFeature?) {
        self.id = id
        self.title = title
        self.icon = icon
        self.feature = feature
    }
}

/// The settings rows that are built, in the order the sheet shows them.
///
/// Nothing unbuilt is listed: a row returns here when its screen exists.
/// The rows are data, not layout, so a test can hold the order.
public enum SettingsCatalog {

    /// The one card of the settings sheet: Devices, Permissions, Approvals,
    /// Appearance, Notifications, Dictation, About, Privacy.
    public static let groups: [[SettingsItem]] = [
        [
            SettingsItem(id: "Devices", title: String(localized: "Devices", table: "Navigation", bundle: .module), icon: .smartphone),
            SettingsItem(id: "Permissions", title: String(localized: "Permissions", table: "Navigation", bundle: .module), icon: .hand),
            SettingsItem(id: "Approvals", title: String(localized: "Approvals", table: "Navigation", bundle: .module), icon: .shieldCheck),
            SettingsItem(id: "Appearance", title: String(localized: "Appearance", table: "Navigation", bundle: .module), icon: .brush),
            SettingsItem(
                id: "Notifications", title: String(localized: "Notifications", bundle: .module),
                icon: .bell, feature: .pushPreferences
            ),
            SettingsItem(
                id: "Claude", title: String(localized: "Claude", table: "Navigation", bundle: .module),
                icon: .zap, feature: .claudeChoicePhone
            ),
            SettingsItem(id: "Dictation", title: String(localized: "Dictation", table: "Navigation", bundle: .module), icon: .microphone),
            SettingsItem(id: "About", title: String(localized: "About", table: "Navigation", bundle: .module), icon: .info),
            SettingsItem(
                id: "Privacy", title: String(localized: "Privacy", table: "Navigation", bundle: .module),
                icon: .shieldCheck, feature: .dataExport
            ),
        ],
    ]

    public static let skillsItem = SettingsItem(
        id: "Skills", title: String(localized: "Skills", table: "Shared", bundle: .module), icon: .listChecks
    )

    /// Both apps opt in only after the current compatible engine advertises the feature.
    public static func groups(supportsSkills: Bool) -> [[SettingsItem]] {
        supportsSkills ? groups + [[skillsItem]] : groups
    }

    /// Every row, in the order the sheet shows them.
    public static var rows: [SettingsItem] {
        groups.flatMap { $0 }
    }

    /// The card the settings sheet shows for an engine that lists `engineFeatures`.
    ///
    /// A row behind an optional route family drops out when the engine does not
    /// list it, and stays out while the features are unknown, before the first
    /// version answer: the row would otherwise open a screen whose first call the
    /// engine refuses.
    public static func groups(for engineFeatures: Set<EngineFeature>?) -> [[SettingsItem]] {
        groups.map { rows in rows.filter { $0.isAvailable(for: engineFeatures) } }
    }

    /// The card for an engine that lists `engineFeatures`, plus the Skills
    /// card when the current compatible engine advertises skills.
    public static func groups(
        for engineFeatures: Set<EngineFeature>?, supportsSkills: Bool
    ) -> [[SettingsItem]] {
        let gated = groups(for: engineFeatures)
        return supportsSkills ? gated + [[skillsItem]] : gated
    }

    /// Every row the sheet shows for an engine that lists `engineFeatures`.
    public static func rows(for engineFeatures: Set<EngineFeature>?) -> [SettingsItem] {
        groups(for: engineFeatures).flatMap { $0 }
    }
}

extension SettingsItem {
    /// Whether the engine lists the route family this row needs, or it needs none.
    func isAvailable(for engineFeatures: Set<EngineFeature>?) -> Bool {
        guard let feature else { return true }
        return engineFeatures?.contains(feature) == true
    }
}
