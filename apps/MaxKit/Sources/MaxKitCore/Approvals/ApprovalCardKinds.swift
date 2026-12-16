import Foundation

/// The glyphs an approval card may carry, mirroring the engine's
/// `ApprovalIcon`. An unknown kind from a newer engine decodes as
/// `.unknown` instead of failing the whole approval, and reads as the
/// generic glyph.
public enum ApprovalIcon: OpenEnum {
    case browser
    case desktop
    case mail
    case github
    case memory
    case goal
    case settings
    case calendar
    case generic
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "browser": self = .browser
        case "desktop": self = .desktop
        case "mail": self = .mail
        case "github": self = .github
        case "memory": self = .memory
        case "goal": self = .goal
        case "settings": self = .settings
        case "calendar": self = .calendar
        case "generic": self = .generic
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .browser: return "browser"
        case .desktop: return "desktop"
        case .mail: return "mail"
        case .github: return "github"
        case .memory: return "memory"
        case .goal: return "goal"
        case .settings: return "settings"
        case .calendar: return "calendar"
        case .generic: return "generic"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The card-title kinds, mirroring the engine's `ApprovalTitleKey`.
/// The engine sends the kind plus typed arguments and the card words
/// the question through the catalog, so the headline is in the owner's
/// language. An unknown kind from a newer engine decodes as `.unknown`
/// instead of failing the whole approval, and reads as the generic title.
public enum ApprovalTitleKey: OpenEnum {
    case browserOpenSite
    case webFetchSend
    case browserReadSite
    case browserUseControl
    case browserSubmitForm
    case desktopReadApp
    case desktopControlApp
    case settingsChange
    case memoryAppend
    case memoryEdit
    case goalRead
    case goalUpdate
    case calendarCreateEvent
    case calendarCreateReminder
    case scheduleCreate
    case scheduleDelete
    case generic
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "browser_open_site": self = .browserOpenSite
        case "web_fetch_send": self = .webFetchSend
        case "browser_read_site": self = .browserReadSite
        case "browser_use_control": self = .browserUseControl
        case "browser_submit_form": self = .browserSubmitForm
        case "desktop_read_app": self = .desktopReadApp
        case "desktop_control_app": self = .desktopControlApp
        case "settings_change": self = .settingsChange
        case "memory_append": self = .memoryAppend
        case "memory_edit": self = .memoryEdit
        case "goal_read": self = .goalRead
        case "goal_update": self = .goalUpdate
        case "calendar_create_event": self = .calendarCreateEvent
        case "calendar_create_reminder": self = .calendarCreateReminder
        case "schedule_create": self = .scheduleCreate
        case "schedule_delete": self = .scheduleDelete
        case "generic": self = .generic
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .browserOpenSite: return "browser_open_site"
        case .webFetchSend: return "web_fetch_send"
        case .browserReadSite: return "browser_read_site"
        case .browserUseControl: return "browser_use_control"
        case .browserSubmitForm: return "browser_submit_form"
        case .desktopReadApp: return "desktop_read_app"
        case .desktopControlApp: return "desktop_control_app"
        case .settingsChange: return "settings_change"
        case .memoryAppend: return "memory_append"
        case .memoryEdit: return "memory_edit"
        case .goalRead: return "goal_read"
        case .goalUpdate: return "goal_update"
        case .calendarCreateEvent: return "calendar_create_event"
        case .calendarCreateReminder: return "calendar_create_reminder"
        case .scheduleCreate: return "schedule_create"
        case .scheduleDelete: return "schedule_delete"
        case .generic: return "generic"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}
