import Foundation

/// One category an approval covers: the tool's own policy category
/// (`web_browsing`, `desktop_control`, `memory`) and the resolved risk
/// category (`payment`, `send`, `delete`, `system_settings`), mirroring
/// the catalog in `docs/permissions.md`.
///
/// An unknown raw value decodes as `.unknown` instead of failing, so one new
/// category from a newer engine never drops the whole approvals list over
/// REST or breaks the live SSE stream. The card shows an unknown category
/// as a neutral card with only Deny enabled.
public enum ApprovalCategory: OpenEnum {
    case webBrowsing
    case desktopControl
    case memory
    case payment
    case send
    case delete
    case systemSettings
    case unknown(raw: String)

    public init(rawValue: String) {
        switch rawValue {
        case "web_browsing": self = .webBrowsing
        case "desktop_control": self = .desktopControl
        case "memory": self = .memory
        case "payment": self = .payment
        case "send": self = .send
        case "delete": self = .delete
        case "system_settings": self = .systemSettings
        default: self = .unknown(raw: rawValue)
        }
    }

    /// The wire value, so an unknown category round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .webBrowsing: return "web_browsing"
        case .desktopControl: return "desktop_control"
        case .memory: return "memory"
        case .payment: return "payment"
        case .send: return "send"
        case .delete: return "delete"
        case .systemSettings: return "system_settings"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a category this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    /// The label the approval card shows for this category.
    public var label: String {
        label(locale: .current)
    }

    /// The label in one locale, for the card rows that already take the
    /// view's locale for their other labels.
    public func label(locale: Locale) -> String {
        // The policy's category names come from its own table, the words
        // other screens use too from Shared.
        let key: String.LocalizationValue
        let table: String
        switch self {
        case .webBrowsing: key = "Web browsing"; table = "PermissionPolicy"
        case .desktopControl: key = "Mac control"; table = "PermissionPolicy"
        case .memory: key = "Memory"; table = "Shared"
        case .payment: key = "Payment"; table = "API"
        case .send: key = "Send"; table = "Shared"
        case .delete: key = "Delete"; table = "Shared"
        case .systemSettings: key = "System settings"; table = "PermissionPolicy"
        case .unknown: key = "Unknown"; table = "Shared"
        }
        return String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
    }
}
