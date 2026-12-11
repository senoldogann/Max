import Foundation

/// Where the MaxAgent LaunchAgent stands with macOS, in the app's own words.
///
/// The Mac app reads `SMAppService.agent(plistName:).status` and maps its raw
/// value through `agentStatus(rawValue:)`; everything the owner reads about
/// the agent comes from here, so the onboarding step and the menu bar agree.
public enum AgentStatus: String, Equatable, Sendable {
    /// Registered and approved: launchd keeps MaxAgent (and so maxd) running.
    case enabled
    /// Registered, but the owner has not approved it in Login Items yet.
    case requiresApproval
    /// Not registered: Max does not start in the background.
    case notRegistered
    /// macOS cannot find the agent in the app bundle.
    case notFound

    /// The short status under the onboarding step's title, in the current locale.
    public var label: String {
        switch self {
        case .enabled:
            return String(localized: "Running in the background", bundle: .module)
        case .requiresApproval:
            return String(localized: "Waiting for your approval", bundle: .module)
        case .notRegistered:
            return String(localized: "Not started", bundle: .module)
        case .notFound:
            return String(localized: "Not found in this copy of Max", bundle: .module)
        }
    }

    /// What the status means and, when the owner can act, what to do.
    public var detail: String {
        switch self {
        case .enabled:
            return String(
                localized: "Max starts at login and keeps working when the window is closed.",
                bundle: .module
            )
        case .requiresApproval:
            return String(
                localized: "Allow Max in System Settings → General → Login Items.",
                bundle: .module
            )
        case .notRegistered:
            return String(
                localized: "Max only works while the app is open.",
                bundle: .module
            )
        case .notFound:
            return String(
                localized: "This copy of Max has no background agent to register.",
                bundle: .module
            )
        }
    }

    /// True when the only way forward is the Login Items pane in System Settings.
    public var needsApproval: Bool {
        self == .requiresApproval
    }

    /// True when registering again could change anything.
    ///
    /// macOS reports an agent that was never registered as `notFound` (its
    /// Background Task Management record does not exist yet), not as
    /// `notRegistered`, so both mean "register it". A plist that is really
    /// missing makes `register()` throw, which the caller shows.
    public var canRegister: Bool {
        self == .notRegistered || self == .notFound
    }
}

/// Maps an `SMAppService.Status` raw value to the app's status.
///
/// The raw values are Apple's: notRegistered 0, enabled 1, requiresApproval 2,
/// notFound 3. Anything else is a status this version of Max does not know,
/// and reads as not found rather than as running.
public func agentStatus(rawValue: Int) -> AgentStatus {
    switch rawValue {
    case 0: return .notRegistered
    case 1: return .enabled
    case 2: return .requiresApproval
    default: return .notFound
    }
}
