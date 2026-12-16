import Foundation
#if canImport(UIKit)
    import UIKit
#endif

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
        case .granted: return String(localized: "Granted", table: "Permissions", bundle: .module)
        case .denied: return String(localized: "Not granted", table: "Permissions", bundle: .module)
        case .notAsked: return String(localized: "Not asked", table: "Permissions", bundle: .module)
        case .limited: return String(localized: "Limited access", table: "Permissions", bundle: .module)
        case .unknown: return String(localized: "Unknown", table: "Shared", bundle: .module)
        }
    }
}

/// Whether the Mac engine can listen for the local double-Esc stop shortcut.
public enum EscapeStopReadiness: OpenEnum {
    case ready
    case needsInputMonitoring
    case unavailable
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "ready": self = .ready
        case "needs_input_monitoring": self = .needsInputMonitoring
        case "unavailable": self = .unavailable
        default: self = .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .ready: return "ready"
        case .needsInputMonitoring: return "needs_input_monitoring"
        case .unavailable: return "unavailable"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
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
    /// Calendar and Reminders (task 440). `nil` from an engine that
    /// predates reporting them, so no row shows for them then.
    public let calendar: PermissionState?
    public let reminders: PermissionState?
    /// Full Disk Access, which lets Max read Messages (task 611). `nil`
    /// from an engine that predates it, so no row shows for it then.
    public let fullDiskAccess: PermissionState?
    /// Contacts, granted, limited or refused. `nil` from an engine that predates it.
    public let contacts: PermissionState?
    /// Older engines omit this field; nil does not mean Input Monitoring was denied.
    public let escStop: EscapeStopReadiness?

    public init(
        accessibility: PermissionState, screenRecording: PermissionState,
        automation: [Automation], fullDiskAccess: PermissionState? = nil,
        calendar: PermissionState? = nil, reminders: PermissionState? = nil,
        contacts: PermissionState? = nil, escStop: EscapeStopReadiness?
    ) {
        self.accessibility = accessibility
        self.screenRecording = screenRecording
        self.automation = automation
        self.fullDiskAccess = fullDiskAccess
        self.calendar = calendar
        self.reminders = reminders
        self.contacts = contacts
        self.escStop = escStop
    }

    enum CodingKeys: String, CodingKey {
        case accessibility, automation, calendar, reminders, contacts
        case screenRecording = "screen_recording"
        case fullDiskAccess = "full_disk_access"
        case escStop = "esc_stop"
    }
}

/// A grant the Mac can ask for (tasks 440, 870). The raw value is the
/// wire name `POST /v1/permissions/request` takes; the prompt or the
/// pane registration is MaxAgent's, raised by the engine.
public enum PermissionRequestKind: String, Sendable {
    case accessibility
    case screenRecording = "screen_recording"
    case inputMonitoring = "input_monitoring"
    case contacts
    case calendar
    case reminders
    case automation

    /// The kind a grant row asks for, or nil where macOS cannot be
    /// asked this way: Full Disk Access has no prompt, and the
    /// microphone is this app's own grant, asked locally.
    public init?(pane: PermissionPane) {
        switch pane {
        case .accessibility: self = .accessibility
        case .screenRecording: self = .screenRecording
        case .inputMonitoring: self = .inputMonitoring
        case .contacts: self = .contacts
        case .calendar: self = .calendar
        case .reminders: self = .reminders
        case .automation: self = .automation
        case .fullDiskAccess, .microphone: return nil
        }
    }

    /// The engine feature that must be listed before this kind may be
    /// sent: Calendar and Reminders ride the original route, every
    /// other kind needs the engine that accepts them all (task 870).
    public var requiredFeature: EngineFeature {
        switch self {
        case .calendar, .reminders: return .permissionRequest
        case .accessibility, .screenRecording, .inputMonitoring, .contacts, .automation:
            return .permissionRequestAll
        }
    }
}

/// Whether the click that asked also opens the System Settings pane:
/// the registration-only kinds, a refusal, a limited grant, or an ask
/// that could not run (`statusAfterAsk` nil, e.g. an older engine)
/// still need a switch flipped there; a grant just given stays put.
public func permissionAskOpensSettings(
    kind: PermissionRequestKind, statusAfterAsk: PermissionState?
) -> Bool {
    switch statusAfterAsk {
    case .granted: return false
    case .limited, .denied, nil: return true
    case .notAsked, .unknown:
        switch kind {
        case .accessibility, .screenRecording, .inputMonitoring: return true
        case .contacts, .calendar, .reminders, .automation: return false
        }
    }
}

/// The Automation target a grant row names, from its row id
/// (`automation:<bundle id>`), or nil for every other row.
public func automationBundleID(forRowID id: String) -> String? {
    let prefix = "automation:"
    guard id.hasPrefix(prefix) else { return nil }
    return String(id.dropFirst(prefix.count))
}

extension Permissions {
    /// This report's state for one askable grant, so the row that asked
    /// reads its own answer; nil where the engine does not report it.
    public func reportedStatus(
        for kind: PermissionRequestKind, bundleID: String?
    ) -> PermissionState? {
        switch kind {
        case .accessibility: return accessibility
        case .screenRecording: return screenRecording
        case .inputMonitoring:
            switch escStop {
            case .ready: return .granted
            case .needsInputMonitoring: return .denied
            case .unavailable, .unknown, nil: return nil
            }
        case .contacts: return contacts
        case .calendar: return calendar
        case .reminders: return reminders
        case .automation:
            return automation.first { $0.bundleID == bundleID }?.status
        }
    }
}

/// The body of `POST /v1/permissions/request`. `bundle_id` names the
/// Automation target and is left out for every other kind: the engine
/// refuses it there, so a client bug is not silently dropped.
struct PermissionRequestBody: Encodable {
    var kind: String
    var bundleID: String?

    enum CodingKeys: String, CodingKey {
        case kind
        case bundleID = "bundle_id"
    }
}

public enum PermissionPane: String, Hashable, Sendable {
    case accessibility = "Accessibility"
    case screenRecording = "Screen & System Audio Recording"
    case automation = "Automation"
    case fullDiskAccess = "Full Disk Access"
    case inputMonitoring = "Input Monitoring"
    case contacts = "Contacts"
    case calendar = "Calendars"
    case reminders = "Reminders"
    case microphone = "Microphone"

    /// The pane as the owner reads it, from the MaxKit catalog.
    /// The raw value stays English: it is the pane's identity.
    public var label: String {
        switch self {
        case .accessibility: return String(localized: "Accessibility", table: "Permissions", bundle: .module)
        case .screenRecording:
            return String(localized: "Screen & System Audio Recording", table: "Permissions", bundle: .module)
        case .automation: return String(localized: "Automation", table: "Permissions", bundle: .module)
        case .fullDiskAccess: return String(localized: "Full Disk Access", table: "Permissions", bundle: .module)
        case .inputMonitoring:
            return String(localized: "Input Monitoring", table: "Permissions", bundle: .module)
        case .contacts: return String(localized: "Contacts", table: "Permissions", bundle: .module)
        case .calendar: return String(localized: "Calendars", table: "Permissions", bundle: .module)
        case .reminders: return String(localized: "Reminders", table: "Permissions", bundle: .module)
        case .microphone: return String(localized: "Microphone", table: "Permissions", bundle: .module)
        }
    }

    /// Local settings links. Values never come from the engine or a tool.
    public var settingsURL: URL? {
        let target: String
        switch self {
        case .accessibility: target = "Privacy_Accessibility"
        case .screenRecording: target = "Privacy_ScreenCapture"
        case .automation: target = "Privacy_Automation"
        case .fullDiskAccess: target = "Privacy_AllFiles"
        case .inputMonitoring: target = "Privacy_ListenEvent"
        case .contacts: target = "Privacy_Contacts"
        case .calendar: target = "Privacy_Calendars"
        case .reminders: target = "Privacy_Reminders"
        case .microphone: target = "Privacy_Microphone"
        }
        return URL(string: "x-apple.systempreferences:com.apple.preference.security?\(target)")
    }
}

/// Where the owner turns the microphone back on: the Microphone pane
/// of System Settings on the Mac, Max's own page in Settings on iOS
/// (task 870). A fixed local link, never from the engine or a tool.
public var microphoneSettingsURL: URL? {
    #if os(iOS)
    return URL(string: UIApplication.openSettingsURLString)
    #else
    return PermissionPane.microphone.settingsURL
    #endif
}

public struct PermissionRow: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let status: PermissionState
    public let pane: PermissionPane
    /// The line under the title: what the row lets Max do, or why it
    /// cannot (the Esc-stop row's unavailable and unknown states).
    public let detail: String
    /// The status words and dot the row shows. Stored, not derived from
    /// `status`, because the Esc-stop row reads "Unavailable" where its
    /// mapped grant state is only `.unknown`.
    public let statusPresentation: PermissionStatusPresentation
    /// Whether the Mac row offers the System Settings button. False once
    /// granted, and for Esc-stop states no grant can fix.
    public let showsSettingsButton: Bool

    init(
        id: String, title: String, status: PermissionState, pane: PermissionPane,
        detail: String? = nil, statusPresentation: PermissionStatusPresentation? = nil,
        showsSettingsButton: Bool? = nil
    ) {
        self.id = id
        self.title = title
        self.status = status
        self.pane = pane
        self.detail = detail ?? permissionDetail(for: pane)
        self.statusPresentation = statusPresentation ?? permissionStatusPresentation(for: status)
        self.showsSettingsButton = showsSettingsButton ?? (status != .granted)
    }

    /// The same row with another detail line (the phone's Esc-stop hint).
    func withDetail(_ detail: String) -> PermissionRow {
        PermissionRow(
            id: id, title: title, status: status, pane: pane, detail: detail,
            statusPresentation: statusPresentation, showsSettingsButton: showsSettingsButton
        )
    }
}

/// The grant rows in order: Accessibility, Screen Recording, Full Disk
/// Access, Esc to stop when the engine reports it, Contacts, Calendar and Reminders when the engine reports them, then
/// one Automation row per app the engine reports.
///
/// `appNames` maps a bundle ID to the app's name on this Mac (the Mac
/// resolves it with `installedAppNames(bundleIDs:)`; the phone, which
/// never shows Automation, passes an empty map). An app that is not
/// installed keeps its bundle ID, the only name there is for it.
public func permissionRows(
    _ permissions: Permissions, appNames: [String: String]
) -> [PermissionRow] {
    return [
        PermissionRow(
            id: "accessibility", title: String(localized: "Accessibility", table: "Permissions", bundle: .module),
            status: permissions.accessibility, pane: .accessibility
        ),
        PermissionRow(
            id: "screen-recording", title: String(localized: "Screen Recording", table: "Permissions", bundle: .module),
            status: permissions.screenRecording, pane: .screenRecording
        ),
    ] + fullDiskAccessRows(permissions) + escStopRows(permissions) + contactsRows(permissions)
        + eventRows(permissions)
        + permissions.automation.map { item in
            let name = appNames[item.bundleID] ?? item.bundleID
            return PermissionRow(
                id: "automation:\(item.bundleID)",
                title: String(localized: "Automation: \(name)", table: "Permissions", bundle: .module),
                status: item.status, pane: .automation
            )
        }
}

/// The Full Disk Access row, or none from an engine that does not report it.
private func fullDiskAccessRows(_ permissions: Permissions) -> [PermissionRow] {
    guard let status = permissions.fullDiskAccess else { return [] }
    return [
        PermissionRow(
            id: "full-disk-access", title: String(localized: "Full Disk Access", table: "Permissions", bundle: .module),
            status: status, pane: .fullDiskAccess
        ),
    ]
}

/// The Contacts row, or none from an engine that does not report it.
private func contactsRows(_ permissions: Permissions) -> [PermissionRow] {
    guard let status = permissions.contacts else { return [] }
    return [
        PermissionRow(id: "contacts", title: PermissionPane.contacts.label, status: status, pane: .contacts),
    ]
}

/// The Calendar and Reminders rows, or none from an engine that does
/// not report them (task 440).
private func eventRows(_ permissions: Permissions) -> [PermissionRow] {
    [
        permissions.calendar.map {
            PermissionRow(
                id: "calendar", title: String(localized: "Calendar", table: "Permissions", bundle: .module),
                status: $0, pane: .calendar
            )
        },
        permissions.reminders.map {
            PermissionRow(
                id: "reminders", title: String(localized: "Reminders", table: "Permissions", bundle: .module),
                status: $0, pane: .reminders
            )
        },
    ].compactMap { $0 }
}

/// The Esc-to-stop row (task 695), or none from an engine that does not
/// report `esc_stop`. Readiness maps onto the grant states the row
/// component already draws; `unavailable` and an unknown value offer no
/// button, because no grant the owner can give fixes them here. The Mac
/// button opens Input Monitoring, where the owner allows MaxAgent, the
/// process the grant must name; nothing prompts without that tap.
private func escStopRows(_ permissions: Permissions) -> [PermissionRow] {
    guard let readiness = permissions.escStop else { return [] }
    let title = String(localized: "Esc to stop", table: "Permissions", bundle: .module)
    switch readiness {
    case .ready:
        return [
            PermissionRow(id: "esc-stop", title: title, status: .granted, pane: .inputMonitoring)
        ]
    case .needsInputMonitoring:
        return [
            PermissionRow(
                id: "esc-stop", title: title, status: .denied, pane: .inputMonitoring,
                detail: String(
                    localized: "Press Esc twice to stop Max. Allow MaxAgent in Input Monitoring to turn this on.",
                    table: "Permissions", bundle: .module
                )
            )
        ]
    case .unavailable:
        return [
            PermissionRow(
                id: "esc-stop", title: title, status: .unknown(readiness.rawValue),
                pane: .inputMonitoring,
                detail: String(
                    localized: "Esc to stop is unavailable on this Mac.",
                    table: "Permissions", bundle: .module
                ),
                statusPresentation: PermissionStatusPresentation(
                    text: String(localized: "Unavailable", table: "Permissions", bundle: .module),
                    dot: nil
                ),
                showsSettingsButton: false
            )
        ]
    case .unknown:
        return [
            PermissionRow(
                id: "esc-stop", title: title, status: .unknown(readiness.rawValue),
                pane: .inputMonitoring,
                detail: String(
                    localized: "This Mac reports a state this app does not know yet.",
                    table: "Permissions", bundle: .module
                ),
                showsSettingsButton: false
            )
        ]
    }
}

/// What one grant lets Max do: the line under the grant's title in
/// Settings and in the welcome window.
public func permissionDetail(for pane: PermissionPane) -> String {
    switch pane {
    case .accessibility:
        return String(localized: "Lets Max read and control other apps.", table: "Permissions", bundle: .module)
    case .screenRecording:
        return String(localized: "Lets Max see the screen for desktop work.", table: "Permissions", bundle: .module)
    case .automation:
        return String(localized: "Lets Max script this app.", table: "Permissions", bundle: .module)
    case .fullDiskAccess:
        return String(localized: "Lets Max read your Messages.", table: "Permissions", bundle: .module)
    case .inputMonitoring:
        return String(
            localized: "Press Esc twice to stop Max while it is controlling your Mac.",
            table: "Permissions", bundle: .module
        )
    case .contacts:
        return String(localized: "Lets Max look up a contact’s phone number or email address.", table: "Permissions", bundle: .module)
    case .calendar:
        return String(localized: "Lets Max read your calendar.", table: "Permissions", bundle: .module)
    case .reminders:
        return String(localized: "Lets Max read your reminders.", table: "Permissions", bundle: .module)
    case .microphone:
        return String(localized: "Lets Max hear you for dictation.", table: "Permissions", bundle: .module)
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
/// no dot while macOS has not asked yet or access is limited. Automation,
/// Calendar and Reminders can be unasked: macOS asks on first use, or from the
/// Mac onboarding row for Calendar and Reminders. Full Disk Access is
/// never asked for; the owner turns it on in System Settings.
public func permissionStatusPresentation(
    for state: PermissionState
) -> PermissionStatusPresentation {
    switch state {
    case .granted:
        return PermissionStatusPresentation(
            text: String(localized: "Granted", table: "Permissions", bundle: .module), dot: .statusGreen
        )
    case .denied:
        return PermissionStatusPresentation(
            text: String(localized: "Not granted", table: "Permissions", bundle: .module), dot: .destructive
        )
    case .limited:
        return PermissionStatusPresentation(
            text: String(localized: "Limited access", table: "Permissions", bundle: .module), dot: nil
        )
    case .notAsked:
        return PermissionStatusPresentation(
            text: String(localized: "Not asked", table: "Permissions", bundle: .module), dot: nil
        )
    case .unknown:
        return PermissionStatusPresentation(
            text: String(localized: "Unknown", table: "Shared", bundle: .module), dot: nil
        )
    }
}
