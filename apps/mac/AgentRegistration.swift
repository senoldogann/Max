import Foundation
import MaxKit
import Observation
import ServiceManagement

/// The UserDefaults key that keeps the first-launch registration to one attempt,
/// so an owner who turns Max off in Login Items is not fought on every launch.
let agentRegistrationAttemptedKey = "agentRegistrationAttempted"

/// The MaxAgent LaunchAgent's registration, as a thin adapter over
/// `SMAppService.agent(plistName:)`.
///
/// The plist ships in Max.app at `Contents/Library/LaunchAgents/` and points
/// at the embedded MaxAgent.app; registering it is what makes launchd start
/// MaxAgent (and so maxd) at login and keep it alive. The status mapping and
/// the words the owner reads are pure (`AgentStatus` in MaxKit); this type
/// only talks to ServiceManagement.
@MainActor
@Observable
final class AgentRegistration {
    private(set) var status: AgentStatus
    private(set) var errorText: String?

    private let service: SMAppService
    private let defaults: UserDefaults

    init(defaults: UserDefaults) {
        self.defaults = defaults
        service = SMAppService.agent(plistName: "dev.senoldogan.max.agent.plist")
        status = agentStatus(rawValue: service.status.rawValue)
    }

    /// Registers the agent on first launch, then only reads its status.
    ///
    /// A failed registration stays visible as `errorText` and is not retried
    /// on its own; the onboarding step offers the retry.
    func registerOnFirstLaunch() {
        refresh()
        guard !defaults.bool(forKey: agentRegistrationAttemptedKey) else { return }
        defaults.set(true, forKey: agentRegistrationAttemptedKey)
        guard status.canRegister else { return }
        register()
    }

    /// Registers the agent now, for the onboarding step's retry.
    func register() {
        do {
            try service.register()
            errorText = nil
        } catch {
            // The system's reason ("Operation not permitted") is not for the
            // owner; the sentence says what they can do.
            errorText = String(
                localized: "Max couldn’t start in the background. Try again, or allow Max in System Settings → General → Login Items."
            )
        }
        refresh()
    }

    /// Reads the status again, for when Max becomes active after the owner
    /// has been to System Settings.
    func refresh() {
        status = agentStatus(rawValue: service.status.rawValue)
    }

    /// Opens System Settings at General → Login Items, where the owner
    /// approves (or turns off) the agent.
    func openLoginItemsSettings() {
        SMAppService.openSystemSettingsLoginItems()
    }
}
