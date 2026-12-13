import Foundation
import MaxKit
import Observation
import OSLog
import ServiceManagement

/// The UserDefaults key that keeps the first-launch registration to one
/// attempt, so an owner who turned Max off at login is not fought on every
/// launch.
let loginItemRegistrationAttemptedKey = "loginItemRegistrationAttempted"

/// Max.app's own login item, as a thin adapter over `SMAppService.mainApp`.
///
/// The MaxAgent LaunchAgent keeps the engine alive; this item is what brings
/// the app itself back at login, so the menu bar item and the approval and
/// pairing notices exist after a restart. The words the owner reads and the
/// state mapping are pure (`LoginItemStatus` in MaxKit); this type only talks
/// to ServiceManagement.
@MainActor
@Observable
final class LoginItemRegistration {
    private(set) var status: LoginItemStatus
    private(set) var errorText: String?

    private let service: SMAppService
    private let defaults: UserDefaults

    init(defaults: UserDefaults) {
        self.defaults = defaults
        service = SMAppService.mainApp
        status = loginItemStatus(rawValue: service.status.rawValue)
    }

    /// The "Open Max at login" switch: on while macOS has Max opening at
    /// login, including while the owner has not approved it yet.
    var isOn: Bool {
        status.isOn
    }

    /// Registers Max at login on the first launch, so the switch is on by
    /// default. Later launches leave it alone: the owner may have turned it
    /// off in Login Items.
    ///
    /// A failed registration stays visible as `errorText` and is not retried
    /// on its own; the switch is the retry.
    func registerOnLaunch() {
        refresh()
        let firstLaunch = !defaults.bool(forKey: loginItemRegistrationAttemptedKey)
        guard loginItemRegistersOnLaunch(firstLaunch: firstLaunch, status: status) else { return }
        defaults.set(true, forKey: loginItemRegistrationAttemptedKey)
        register()
    }

    /// Turns the switch on now.
    func enable() {
        register()
    }

    /// Turns the switch off now, once macOS has dropped the item.
    func disable() async {
        do {
            try await service.unregister()
            errorText = nil
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not unregister Max as a login item: \(error.localizedDescription, privacy: .public)")
            // The system's reason is not for the owner; the sentence says
            // where the same switch lives in System Settings.
            errorText = String(
                localized: "Max couldn’t turn this off. Change it in System Settings → General → Login Items."
            )
        }
        refresh()
    }

    /// Reads the status again, for when Max becomes active after the owner
    /// has been to System Settings.
    func refresh() {
        status = loginItemStatus(rawValue: service.status.rawValue)
    }

    /// Opens System Settings at General → Login Items, where the owner
    /// approves (or turns off) Max.
    func openLoginItemsSettings() {
        SMAppService.openSystemSettingsLoginItems()
    }

    private func register() {
        do {
            try service.register()
            errorText = nil
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not register Max as a login item: \(error.localizedDescription, privacy: .public)")
            // The system's reason ("Operation not permitted") is not for the
            // owner; the sentence says what they can do.
            errorText = String(
                localized: "Max couldn’t turn this on. Try again, or allow Max in System Settings → General → Login Items."
            )
        }
        refresh()
    }
}
