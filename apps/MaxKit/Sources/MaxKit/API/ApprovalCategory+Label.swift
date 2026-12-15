import Foundation

extension ApprovalCategory {
    /// The label the approval card shows for this category.
    public var label: String {
        label(locale: .current)
    }

    /// The label in one locale, for the card rows that already take the
    /// view's locale for their other labels.
    public func label(locale: Locale) -> String {
        let key: String.LocalizationValue
        switch self {
        case .webBrowsing: key = "Web browsing"
        case .desktopControl: key = "Mac control"
        case .memory: key = "Memory"
        case .payment: key = "Payment"
        case .send: key = "Send"
        case .delete: key = "Delete"
        case .systemSettings: key = "System settings"
        case .runCommands: key = "Run commands"
        case .unknown: key = "Unknown"
        }
        return String(localized: LocalizedStringResource(key, locale: locale, bundle: .module))
    }
}
