import Foundation

/// One word or sentence from the permission-policy catalog, in `locale`.
private func policyWord(_ key: String.LocalizationValue, table: String = permissionPolicyTable, locale: Locale) -> String {
    String(
        localized: LocalizedStringResource(
            key, table: table, locale: locale, bundle: .module
        )
    )
}

/// One row title, e.g. "Web browsing", in the app's language. The titles
/// are nouns that cannot read as a command next to a choice ("Silme" would
/// also read as "Don't delete"). An ID this build does not know shows its
/// raw string, since there is no title for it.
public func policyCategoryTitle(_ id: PolicyCategoryID, locale: Locale) -> String {
    switch id {
    case .webBrowsing: return policyWord("Web browsing", locale: locale)
    case .desktopControl: return policyWord("Mac control", locale: locale)
    case .memory: return policyWord("Memory", table: "Shared", locale: locale)
    case .payment: return policyWord("Payments", locale: locale)
    case .send: return policyWord("Sending", locale: locale)
    case .delete: return policyWord("Deleting", locale: locale)
    case .systemSettings: return policyWord("System settings", locale: locale)
    case .runCommands: return policyWord("Run commands", locale: locale)
    case .unknown(let raw): return raw
    }
}

/// What one row covers, in one line under its title, so the owner knows
/// what a choice applies to. Nil for an ID this build does not know.
public func policyCategoryDetail(_ id: PolicyCategoryID, locale: Locale) -> String? {
    switch id {
    case .webBrowsing:
        return policyWord("Opening and reading websites", locale: locale)
    case .desktopControl:
        return policyWord("Clicking and typing in your Mac’s apps", locale: locale)
    case .memory:
        return policyWord("Saving what Max learns about you", locale: locale)
    case .payment:
        return policyWord("Completing a purchase or entering card details", locale: locale)
    case .send:
        return policyWord("Sending messages, emails or posts", locale: locale)
    case .delete:
        return policyWord("Deleting files, emails or records", locale: locale)
    case .systemSettings:
        return policyWord("Changing System Settings or Max’s Soul", locale: locale)
    case .runCommands:
        return policyWord("Running commands on your Mac", locale: locale)
    case .unknown:
        return nil
    }
}

/// One choice label: Default, Allow, Ask or Block. A stored value this build
/// does not know reads as Block, so the label never suggests a looser rule.
public func policyChoiceLabel(_ choice: PolicyChoice, locale: Locale) -> String {
    switch choice {
    case .inherit: return policyWord("Default", locale: locale)
    case .allow: return policyWord("Allow", table: "Shared", locale: locale)
    case .ask: return policyWord("Ask", locale: locale)
    case .block: return policyWord("Block", locale: locale)
    case .invalid: return policyWord("Block", locale: locale)
    }
}
