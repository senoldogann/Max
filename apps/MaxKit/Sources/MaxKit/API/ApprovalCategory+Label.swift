import Foundation

extension ApprovalCategory {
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
        case .runCommands: key = "Run commands"; table = "PermissionPolicy"
        case .unknown: key = "Unknown"; table = "Shared"
        }
        return String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
    }
}
