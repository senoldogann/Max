import Foundation

public enum PermissionState: String, Decodable, Equatable, Sendable {
    case granted
    case denied
    case notAsked = "not_asked"

    public var label: String {
        switch self {
        case .granted: return String(localized: "Granted", bundle: .module)
        case .denied: return String(localized: "Not granted", bundle: .module)
        case .notAsked: return String(localized: "Not asked", bundle: .module)
        }
    }
}

public struct Permissions: Decodable, Equatable, Sendable {
    public struct Automation: Decodable, Equatable, Sendable {
        public let bundleID: String
        public let status: PermissionState

        enum CodingKeys: String, CodingKey {
            case bundleID = "bundle_id"
            case status
        }
    }

    public let accessibility: PermissionState
    public let screenRecording: PermissionState
    public let automation: [Automation]

    enum CodingKeys: String, CodingKey {
        case accessibility, automation
        case screenRecording = "screen_recording"
    }
}

public enum PermissionPane: String, Hashable, Sendable {
    case accessibility = "Accessibility"
    case screenRecording = "Screen & System Audio Recording"
    case automation = "Automation"

    /// The pane as the owner reads it, from the MaxKit catalog.
    /// The raw value stays English: it is the pane's identity.
    public var label: String {
        switch self {
        case .accessibility: return String(localized: "Accessibility", bundle: .module)
        case .screenRecording:
            return String(localized: "Screen & System Audio Recording", bundle: .module)
        case .automation: return String(localized: "Automation", bundle: .module)
        }
    }

    /// Local settings links. Values never come from the engine or a tool.
    public var settingsURL: URL? {
        let target: String
        switch self {
        case .accessibility: target = "Privacy_Accessibility"
        case .screenRecording: target = "Privacy_ScreenCapture"
        case .automation: target = "Privacy_Automation"
        }
        return URL(string: "x-apple.systempreferences:com.apple.preference.security?\(target)")
    }
}

public struct PermissionRow: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let status: PermissionState
    public let pane: PermissionPane
}

public func permissionRows(_ permissions: Permissions) -> [PermissionRow] {
    [
        PermissionRow(
            id: "accessibility", title: String(localized: "Accessibility", bundle: .module),
            status: permissions.accessibility, pane: .accessibility
        ),
        PermissionRow(
            id: "screen-recording", title: String(localized: "Screen Recording", bundle: .module),
            status: permissions.screenRecording, pane: .screenRecording
        ),
    ] + permissions.automation.map { item in
        PermissionRow(
            id: "automation:\(item.bundleID)",
            title: String(localized: "Automation: \(item.bundleID)", bundle: .module),
            status: item.status, pane: .automation
        )
    }
}

/// How one grant's status reads in a settings row: its text, the color
/// token for that text (and the dot, when shown), and whether a dot shows.
public struct PermissionStatusPresentation: Equatable, Sendable {
    public let text: String
    public let colorToken: MaxTheme.ColorToken
    public let showsDot: Bool

    public init(text: String, colorToken: MaxTheme.ColorToken, showsDot: Bool) {
        self.text = text
        self.colorToken = colorToken
        self.showsDot = showsDot
    }
}

/// The settings row's status for one grant. A grant the Mac has not been
/// asked about yet reads as unknown from the phone.
public func permissionStatusPresentation(
    for state: PermissionState
) -> PermissionStatusPresentation {
    switch state {
    case .granted:
        return PermissionStatusPresentation(
            text: String(localized: "Granted", bundle: .module), colorToken: .statusGreen, showsDot: true
        )
    case .denied:
        return PermissionStatusPresentation(
            text: String(localized: "Not granted", bundle: .module), colorToken: .textSecondary, showsDot: false
        )
    case .notAsked:
        return PermissionStatusPresentation(
            text: String(localized: "Unknown", bundle: .module), colorToken: .textTertiary, showsDot: false
        )
    }
}
