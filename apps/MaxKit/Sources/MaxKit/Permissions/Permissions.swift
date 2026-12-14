import Foundation

/// The state of one macOS grant, as `GET /v1/permissions` names it.
///
/// An unknown state from a newer engine decodes as `.unknown` instead
/// of failing the whole permissions list, so the row still shows.
public enum PermissionState: OpenEnum {
    case granted
    case denied
    case notAsked
    case limited
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "granted": self = .granted
        case "denied": self = .denied
        case "not_asked": self = .notAsked
        case "limited": self = .limited
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown state round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .granted: return "granted"
        case .denied: return "denied"
        case .notAsked: return "not_asked"
        case .limited: return "limited"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a state this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    public var label: String {
        switch self {
        case .granted: return String(localized: "Granted", bundle: .module)
        case .denied: return String(localized: "Not granted", bundle: .module)
        case .notAsked: return String(localized: "Not asked", bundle: .module)
        case .limited: return String(localized: "Limited access", bundle: .module)
        case .unknown: return String(localized: "Unknown", bundle: .module)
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
    public let contacts: PermissionState?

    init(
        accessibility: PermissionState, screenRecording: PermissionState,
        automation: [Automation], contacts: PermissionState? = nil
    ) {
        self.accessibility = accessibility
        self.screenRecording = screenRecording
        self.automation = automation
        self.contacts = contacts
    }

    enum CodingKeys: String, CodingKey {
        case accessibility, automation, contacts
        case screenRecording = "screen_recording"
    }
}

public enum PermissionPane: String, Hashable, Sendable {
    case accessibility = "Accessibility"
    case screenRecording = "Screen & System Audio Recording"
    case automation = "Automation"
    case contacts = "Contacts"

    /// The pane as the owner reads it, from the MaxKit catalog.
    /// The raw value stays English: it is the pane's identity.
    public var label: String {
        switch self {
        case .accessibility: return String(localized: "Accessibility", bundle: .module)
        case .screenRecording:
            return String(localized: "Screen & System Audio Recording", bundle: .module)
        case .automation: return String(localized: "Automation", bundle: .module)
        case .contacts: return String(localized: "Contacts", bundle: .module)
        }
    }

    /// Local settings links. Values never come from the engine or a tool.
    public var settingsURL: URL? {
        let target: String
        switch self {
        case .accessibility: target = "Privacy_Accessibility"
        case .screenRecording: target = "Privacy_ScreenCapture"
        case .automation: target = "Privacy_Automation"
        case .contacts: target = "Privacy_Contacts"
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

/// The grant rows in order: Accessibility, Screen Recording, Contacts when reported, then one
/// Automation row per app the engine reports.
///
/// `appNames` maps a bundle ID to the app's name on this Mac (the Mac
/// resolves it with `installedAppNames(bundleIDs:)`; the phone, which
/// never shows Automation, passes an empty map). An app that is not
/// installed keeps its bundle ID, the only name there is for it.
public func permissionRows(
    _ permissions: Permissions, appNames: [String: String]
) -> [PermissionRow] {
    var rows = [
        PermissionRow(
            id: "accessibility", title: String(localized: "Accessibility", bundle: .module),
            status: permissions.accessibility, pane: .accessibility
        ),
        PermissionRow(
            id: "screen-recording", title: String(localized: "Screen Recording", bundle: .module),
            status: permissions.screenRecording, pane: .screenRecording
        ),
    ]
    if let contacts = permissions.contacts {
        rows.append(PermissionRow(
            id: "contacts", title: PermissionPane.contacts.label, status: contacts, pane: .contacts
        ))
    }
    return rows + permissions.automation.map { item in
        let name = appNames[item.bundleID] ?? item.bundleID
        return PermissionRow(
            id: "automation:\(item.bundleID)",
            title: String(localized: "Automation: \(name)", bundle: .module),
            status: item.status, pane: .automation
        )
    }
}

/// What one grant lets Max do: the line under the grant's title in
/// Settings and in the welcome window.
public func permissionDetail(for pane: PermissionPane) -> String {
    switch pane {
    case .accessibility:
        return String(localized: "Lets Max read and control other apps.", bundle: .module)
    case .screenRecording:
        return String(localized: "Lets Max see the screen for desktop work.", bundle: .module)
    case .automation:
        return String(localized: "Lets Max script this app.", bundle: .module)
    case .contacts:
        return String(localized: "Lets Max look up a contact’s phone number or email address.", bundle: .module)
    }
}

/// How one grant's status reads in a row: its words, always drawn in
/// `textSecondary`, and the color of the dot before them, if any. The
/// color sits in the dot, never in the words, so they stay readable.
public struct PermissionStatusPresentation: Equatable, Sendable {
    public let text: String
    public let dot: MaxTheme.ColorToken?

    public init(text: String, dot: MaxTheme.ColorToken?) {
        self.text = text
        self.dot = dot
    }
}

/// The status of one grant, the same in Settings on both devices and in
/// the welcome window: a green dot when granted, a red dot when refused,
/// no dot while macOS has not asked yet or access is limited.
public func permissionStatusPresentation(
    for state: PermissionState
) -> PermissionStatusPresentation {
    switch state {
    case .granted:
        return PermissionStatusPresentation(
            text: String(localized: "Granted", bundle: .module), dot: .statusGreen
        )
    case .denied:
        return PermissionStatusPresentation(
            text: String(localized: "Not granted", bundle: .module), dot: .destructive
        )
    case .limited:
        return PermissionStatusPresentation(
            text: String(localized: "Limited access", bundle: .module), dot: nil
        )
    case .notAsked:
        return PermissionStatusPresentation(
            text: String(localized: "Not asked", bundle: .module), dot: nil
        )
    case .unknown:
        return PermissionStatusPresentation(
            text: String(localized: "Unknown", bundle: .module), dot: nil
        )
    }
}
