import Foundation

/// Where Max.app itself stands as a login item, in the owner's words.
///
/// The Mac app reads `SMAppService.mainApp.status` and maps its raw value
/// through `loginItemStatus(rawValue:)`, the same way it reads the MaxAgent
/// LaunchAgent. The agent keeps the engine running; registering the app
/// itself is what brings the menu bar item, the approval poller and the
/// pairing prompts back after a restart, because they start with the app.
public enum LoginItemStatus: String, Equatable, Sendable {
    /// Registered and approved: Max opens by itself at login.
    case enabled
    /// Registered, but the owner has not approved it in Login Items yet.
    case requiresApproval
    /// Not registered: Max opens only when the owner opens it.
    case notRegistered
    /// macOS has no record of the item. That is how macOS reports an item
    /// that was never registered, so it reads and acts as `notRegistered`;
    /// a real problem makes `register()` throw instead.
    case notFound

    /// The status on the "Open Max at login" row, in the current locale.
    public var label: String {
        switch self {
        case .enabled:
            return String(localized: "Opens at login", bundle: .module)
        case .requiresApproval:
            return String(localized: "Waiting for your approval", bundle: .module)
        case .notRegistered, .notFound:
            return String(localized: "Off", bundle: .module)
        }
    }

    /// What the status means and, when the owner can act, what to do.
    public var detail: String {
        switch self {
        case .enabled:
            return String(
                localized:
                    "Max comes back by itself after a restart, with its menu bar item, approvals and pairing.",
                bundle: .module
            )
        case .requiresApproval:
            return String(
                localized: "Allow Max in System Settings → General → Login Items.",
                bundle: .module
            )
        case .notRegistered, .notFound:
            return String(localized: "Max opens only when you open it.", bundle: .module)
        }
    }

    /// The switch reads on while macOS has Max opening at login, including
    /// while it waits for the owner's approval.
    public var isOn: Bool {
        self == .enabled || self == .requiresApproval
    }

    /// True when the only way forward is the Login Items pane in System Settings.
    public var needsApproval: Bool {
        self == .requiresApproval
    }

    /// True when registering again could change anything.
    public var canRegister: Bool {
        self == .notRegistered || self == .notFound
    }
}

/// Maps an `SMAppService.Status` raw value to the login item's status.
///
/// The raw values are Apple's: notRegistered 0, enabled 1, requiresApproval 2,
/// notFound 3. Anything else is a status this version of Max does not know,
/// and reads as not found rather than as on.
public func loginItemStatus(rawValue: Int) -> LoginItemStatus {
    switch rawValue {
    case 0: return .notRegistered
    case 1: return .enabled
    case 2: return .requiresApproval
    default: return .notFound
    }
}

/// True when Max should register itself at login on this launch: only the
/// first one, and only while macOS has the item off. That makes "Open Max at
/// login" on by default without fighting an owner who turned it off in Login
/// Items.
public func loginItemRegistersOnLaunch(firstLaunch: Bool, status: LoginItemStatus) -> Bool {
    firstLaunch && status.canRegister
}
