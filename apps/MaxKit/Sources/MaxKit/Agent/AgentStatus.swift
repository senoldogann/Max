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
    /// macOS has no record of the agent. That is how macOS reports an agent
    /// that was never registered, so it reads the same as `notRegistered`;
    /// a plist that is really missing makes `register()` throw instead.
    case notFound

    /// The short status under the onboarding step's title, in the current locale.
    public var label: String {
        switch self {
        case .enabled:
            return String(localized: "Running in the background", table: "Agent", bundle: .module)
        case .requiresApproval:
            return String(localized: "Waiting for your approval", table: "Agent", bundle: .module)
        case .notRegistered, .notFound:
            return String(localized: "Not started", table: "Agent", bundle: .module)
        }
    }

    /// What the status means and, when the owner can act, what to do.
    public var detail: String {
        switch self {
        case .enabled:
            return String(
                localized: "Max starts at login and keeps working when the window is closed.", table: "Agent",
                bundle: .module
            )
        case .requiresApproval:
            return String(
                localized: "Allow Max in System Settings → General → Login Items.", table: "Agent",
                bundle: .module
            )
        case .notRegistered, .notFound:
            return String(
                localized: "Max only works while the app is open.", table: "Agent",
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

/// What a launch does about the MaxAgent LaunchAgent registration, decided
/// from the status macOS reports and the durable record: whether a launch
/// has handled registration (`attempted`), the digest of the plist launchd
/// was last given (`registeredDigest`), this bundle's plist digest, and the
/// digest a changed-plist re-register set out to apply
/// (`reregisterDigest`, recorded before unregistering).
public enum AgentRegistrationAction: Equatable, Sendable {
    /// Register now: the first launch, a retry of a first registration that
    /// never took, or finishing a re-register that was cut off after
    /// unregistering.
    case register
    /// The agent is already on at the first launch; record that and
    /// register nothing, so turning it off later is never undone.
    case markHandled
    /// The agent is enabled on an older plist: record the intent, then
    /// unregister and register so launchd runs this bundle's plist.
    case reregisterPlist
    /// A re-register took (or its intent is stale) and only clearing the
    /// recorded intent was lost.
    case finishReregister
    /// Nothing: registered as this bundle ships it, waiting for approval,
    /// or turned off by the owner after a handled launch.
    case none
}

/// The attempted flag is written only once the agent reads on, never before
/// registering: a failed first registration is retried at the next launch
/// instead of being spent. An owner who turns the agent off after a handled
/// launch is not fought — that state has no recorded re-register intent.
public func agentRegistrationAction(
    status: AgentStatus, attempted: Bool, registeredDigest: String?,
    bundledDigest: String?, reregisterDigest: String?
) -> AgentRegistrationAction {
    if !attempted {
        return status.canRegister ? .register : .markHandled
    }
    if reregisterDigest != nil {
        if status.canRegister { return .register }
        if registeredDigest == reregisterDigest || registeredDigest == bundledDigest {
            return .finishReregister
        }
    }
    if status == .enabled, let bundledDigest, registeredDigest != bundledDigest {
        return .reregisterPlist
    }
    return .none
}

/// What `register()` writes to the durable record once
/// `SMAppService.register()` has returned or thrown.
public enum AgentRegistrationRecord: Equatable, Sendable {
    /// Registering threw: nothing is written, so the next launch retries.
    case nothing
    /// Registered, but the agent does not read on yet: only the plist
    /// digest launchd was given. The first registration stays unhandled.
    case digest
    /// Registered and the agent reads on: the digest, the attempted flag,
    /// and any re-register intent cleared.
    case handled
}

/// The attempted flag and the cleared intent are written only after a
/// registration that succeeded and reads on afterwards, never before
/// registering and never after a throw.
public func agentRegistrationRecord(
    registered: Bool, statusAfter: AgentStatus
) -> AgentRegistrationRecord {
    guard registered else { return .nothing }
    return statusAfter.canRegister ? .digest : .handled
}
