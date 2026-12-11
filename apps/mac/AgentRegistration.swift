import CryptoKit
import Foundation
import MaxKit
import Observation
import OSLog
import ServiceManagement

/// The UserDefaults key that keeps the first-launch registration to one attempt,
/// so an owner who turns Max off in Login Items is not fought on every launch.
let agentRegistrationAttemptedKey = "agentRegistrationAttempted"

/// The UserDefaults key holding the SHA-256 of the plist the agent was last
/// registered with. launchd keeps the plist it got at registration, so a
/// changed plist (such as a new ProcessType) only applies after registering again.
let agentPlistDigestKey = "agentPlistDigest"

private let agentPlistName = "dev.senoldogan.max.agent.plist"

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
        service = SMAppService.agent(plistName: agentPlistName)
        status = agentStatus(rawValue: service.status.rawValue)
    }

    /// Registers the agent on first launch. Later launches only register
    /// again when the bundled plist differs from the one launchd was given.
    ///
    /// A failed registration stays visible as `errorText` and is not retried
    /// on its own; the onboarding step offers the retry.
    func registerOnLaunch() async {
        refresh()
        guard defaults.bool(forKey: agentRegistrationAttemptedKey) else {
            defaults.set(true, forKey: agentRegistrationAttemptedKey)
            guard status.canRegister else { return }
            register()
            return
        }
        await registerChangedPlist()
    }

    /// Unregisters and registers the enabled agent once after an update that
    /// changed its plist, so launchd runs the job as this build ships it.
    private func registerChangedPlist() async {
        guard status == .enabled, let digest = Self.bundledPlistDigest(),
              defaults.string(forKey: agentPlistDigestKey) != digest
        else { return }
        do {
            try await service.unregister()
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not unregister the agent to apply its new plist: \(error.localizedDescription, privacy: .public)")
            return
        }
        register()
    }

    /// The SHA-256 of the agent plist inside this app, or nil when the
    /// bundle has none (a development build run from Xcode without it).
    private static func bundledPlistDigest() -> String? {
        let url = Bundle.main.bundleURL
            .appendingPathComponent("Contents/Library/LaunchAgents")
            .appendingPathComponent(agentPlistName)
        guard FileManager.default.fileExists(atPath: url.path) else { return nil }
        do {
            let data = try Data(contentsOf: url)
            return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not read the bundled agent plist: \(error.localizedDescription, privacy: .public)")
            return nil
        }
    }

    /// Registers the agent now, for the onboarding step's retry.
    func register() {
        do {
            try service.register()
            errorText = nil
            defaults.set(Self.bundledPlistDigest(), forKey: agentPlistDigestKey)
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
