import Foundation

/// A catalog row that has no policy ID yet: it shows its title and "Coming
/// soon", grey and not tappable. Files, Messages and Connectors in
/// `docs/permissions.md`.
public enum UpcomingPermissionArea: String, CaseIterable, Sendable {
    case files
    case messages
    case connectors
}

/// One row title, e.g. "Web browsing", in the app's language. An ID this
/// build does not know shows its raw string, since there is no title for it.
public func policyCategoryTitle(_ id: PolicyCategoryID, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: permissionPolicyTable, locale: locale, bundle: .module
            )
        )
    }
    switch id {
    case .webBrowsing: return word("Web browsing")
    case .desktopControl: return word("Mac control")
    case .memory: return word("Memory")
    case .payment: return word("Payment")
    case .send: return word("Send")
    case .delete: return word("Delete")
    case .systemSettings: return word("System settings")
    case .unknown(let raw): return raw
    }
}

/// One choice label: Default, Allow, Ask or Block. A stored value this build
/// does not know reads as Block, so the label never suggests a looser rule.
public func policyChoiceLabel(_ choice: PolicyChoice, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: permissionPolicyTable, locale: locale, bundle: .module
            )
        )
    }
    switch choice {
    case .inherit: return word("Default")
    case .allow: return word("Allow")
    case .ask: return word("Ask")
    case .block: return word("Block")
    case .invalid: return word("Block")
    }
}

/// "Coming soon" / "Yakında", for a row with no policy ID yet.
public func policyComingSoonLabel(locale: Locale) -> String {
    String(
        localized: LocalizedStringResource(
            "Coming soon", table: permissionPolicyTable, locale: locale, bundle: .module
        )
    )
}

/// The title of one upcoming area: Files, Messages or Connectors.
public func upcomingPermissionTitle(_ area: UpcomingPermissionArea, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: permissionPolicyTable, locale: locale, bundle: .module
            )
        )
    }
    switch area {
    case .files: return word("Files")
    case .messages: return word("Messages")
    case .connectors: return word("Connectors")
    }
}
