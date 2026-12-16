import MaxKit
import SwiftUI

// The Settings window's sidebar sections and its connection to Max on this
// Mac, split out of `MacSettingsView.swift` to keep it under 400 lines.

/// One sidebar section. Devices, Permissions, Approvals, Appearance, Notifications, Dictation,
/// About and Privacy mirror the iOS catalog, in its order; Engine, Quick ask, Claude, Browser,
/// Reports and Setup exist only on the Mac.
enum MacSettingsPane: String, CaseIterable, Identifiable {
    case devices
    case permissions
    case approvals
    case appearance
    case notifications
    case privacy
    case claude
    case about
    case dictation
    case skills
    case engine
    case quickAsk
    case browser
    case reports
    case setup

    var id: String { rawValue }

    /// The sections that mirror the iOS Settings list: one per catalog row,
    /// in the catalog's order, so the two apps' lists never drift apart.
    static func mirrored(engineFeatures: Set<EngineFeature>?, supportsSkills: Bool) -> [MacSettingsPane] {
        SettingsCatalog.groups(for: engineFeatures, supportsSkills: supportsSkills).flatMap { $0 }
            .compactMap { MacSettingsPane(rawValue: $0.id.lowercased()) }
    }

    /// The sections whose screens only the Mac has, after the mirrored ones.
    static var macOnly: [MacSettingsPane] { [.engine, .quickAsk, .claude, .browser, .reports, .setup] }

    /// The iOS Settings row this section mirrors, when it has one.
    var catalogItem: SettingsItem? {
        switch self {
        case .devices, .permissions, .approvals, .appearance, .dictation, .about, .privacy, .notifications:
            SettingsCatalog.rows.first { $0.id == rawValue.capitalized }
        case .skills:
            SettingsCatalog.skillsItem
        case .engine, .quickAsk, .claude, .browser, .reports, .setup:
            nil
        }
    }

    var title: String {
        if let catalogItem {
            return catalogItem.title
        }
        switch self {
        case .engine:
            return String(localized: "Engine")
        case .quickAsk:
            return String(localized: "Quick ask")
        case .claude:
            return String(localized: "Claude")
        case .browser:
            return String(localized: "Browser")
        case .reports:
            return String(localized: "Reports")
        case .setup:
            return String(localized: "Setup")
        case .notifications:
            return String(localized: "Notifications")
        case .devices, .permissions, .approvals, .appearance, .dictation, .skills, .about, .privacy:
            return rawValue.capitalized
        }
    }

    var icon: MaxIcon {
        if let catalogItem {
            return catalogItem.icon
        }
        switch self {
        case .engine:
            return .plug
        case .quickAsk:
            return .chat
        case .claude:
            return .zap
        case .browser:
            return .globe
        case .reports:
            return .reportProblem
        case .notifications:
            return .bell
        case .setup, .devices, .permissions, .approvals, .appearance, .dictation, .skills, .about, .privacy:
            return .listChecks
        }
    }
}

/// The Settings window's way to Max on this Mac.
enum SettingsConnection {
    /// The first frame, before the token is read.
    case connecting
    /// A client with the token Max last wrote.
    case connected(token: String, client: MaxClient)
    /// No token yet: Max has not started.
    case failed(String)

    /// The token of the live connection, or nil before one is open.
    var token: String? {
        if case .connected(let token, _) = self {
            return token
        }
        return nil
    }

    /// The live client, or nil before Max has written its token.
    var client: MaxClient? {
        if case .connected(_, let client) = self {
            return client
        }
        return nil
    }
}

/// Reads Max's token again. The same token keeps the current client, so
/// the panes keep their state; a new one makes a new client, and the
/// panes reload with it.
@MainActor
func readSettingsConnection(keeping current: SettingsConnection) -> SettingsConnection {
    let engineURL = MacConnection.engineURL
    do {
        let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
        if case .connected(let known, _) = current, known == token {
            return current
        }
        let client = MaxClient(
            baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared
        )
        return .connected(token: token, client: client)
    } catch {
        return .failed(localEngineErrorText(for: error))
    }
}
