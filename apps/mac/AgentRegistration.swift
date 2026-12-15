import CryptoKit
import Foundation
import MaxKit
import Observation
import OSLog
import ServiceManagement

/// The UserDefaults key recording that a launch has handled registration
/// (the agent read on), so an owner who turns Max off in Login Items is not
/// fought on every launch. Written only once the agent is on, never before
/// registering: a failed first registration is retried at the next launch.
let agentRegistrationAttemptedKey = "agentRegistrationAttempted"

/// The UserDefaults key holding the SHA-256 of the plist the agent was last
/// registered with. launchd keeps the plist it got at registration, so a
/// changed plist (such as a new ProcessType) only applies after registering again.
let agentPlistDigestKey = "agentPlistDigest"

/// The UserDefaults key holding the digest a changed-plist re-register set
/// out to apply, recorded before unregistering. If registering then fails
/// or the app is killed, the next launch finishes the re-register instead
/// of leaving the agent off; cleared once the agent reads on.
let agentPlistReregisterDigestKey = "agentPlistReregisterDigest"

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

    /// Registers the agent on first launch, retrying at later launches
    /// until it takes. Later launches otherwise only register again when
    /// the bundled plist differs from the one launchd was given, or to
    /// finish a re-register that was cut off after unregistering. The
    /// decision is `agentRegistrationAction`; this only carries it out.
    ///
    /// A failed registration stays visible as `errorText`; the onboarding
    /// step offers the retry now, and the next launch retries on its own.
    func registerOnLaunch() async {
        refresh()
        let bundledDigest = Self.bundledPlistDigest()
        switch agentRegistrationAction(
            status: status,
            attempted: defaults.bool(forKey: agentRegistrationAttemptedKey),
            registeredDigest: defaults.string(forKey: agentPlistDigestKey),
            bundledDigest: bundledDigest,
            reregisterDigest: defaults.string(forKey: agentPlistReregisterDigestKey)
        ) {
        case .register:
            register()
        case .markHandled:
            defaults.set(true, forKey: agentRegistrationAttemptedKey)
        case .reregisterPlist:
            if let bundledDigest { await registerChangedPlist(digest: bundledDigest) }
        case .finishReregister:
            defaults.removeObject(forKey: agentPlistReregisterDigestKey)
            defaults.set(true, forKey: agentRegistrationAttemptedKey)
        case .none:
            break
        }
    }

    /// Unregisters and registers the enabled agent once after an update that
    /// changed its plist, so launchd runs the job as this build ships it.
    /// The intent is recorded first, so a failure after unregistering is
    /// finished at the next launch rather than leaving the agent off.
    private func registerChangedPlist(digest: String) async {
        defaults.set(digest, forKey: agentPlistReregisterDigestKey)
        do {
            try await service.unregister()
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not unregister the agent to apply its new plist: \(error.localizedDescription, privacy: .public)")
            // Still enabled on the old plist; clearing the intent lets the
            // next launch decide on the changed plist again.
            defaults.removeObject(forKey: agentPlistReregisterDigestKey)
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

    /// Registers the agent now, for the onboarding step's retry. Once it
    /// reads on, registration is handled and any re-register intent is done;
    /// what is written when is `agentRegistrationRecord`.
    func register() {
        var registered = false
        do {
            try service.register()
            registered = true
            errorText = nil
        } catch {
            // The system's reason ("Operation not permitted") is not for the
            // owner; the sentence says what they can do.
            errorText = String(
                localized: "Max couldn’t start in the background. Try again, or allow Max in System Settings → General → Login Items."
            )
        }
        refresh()
        let record = agentRegistrationRecord(registered: registered, statusAfter: status)
        if record != .nothing {
            defaults.set(Self.bundledPlistDigest(), forKey: agentPlistDigestKey)
        }
        if record == .handled {
            defaults.set(true, forKey: agentRegistrationAttemptedKey)
            defaults.removeObject(forKey: agentPlistReregisterDigestKey)
        }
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
