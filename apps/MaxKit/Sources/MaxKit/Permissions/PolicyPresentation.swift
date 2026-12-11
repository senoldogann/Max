import Foundation

/// How the Permissions screen presents the policy and the macOS grants:
/// the pure row decisions both apps share, and the sentences they show.
/// The screen itself is `PermissionPolicyScreen`; nothing here decides
/// whether an action runs, the engine does that from its stored policy.

/// One sentence from the permission-policy catalog, in `locale`.
func policySentence(_ key: String.LocalizationValue, locale: Locale) -> String {
    String(
        localized: LocalizedStringResource(
            key, table: permissionPolicyTable, locale: locale, bundle: .module
        )
    )
}

/// The policy rows in catalog order. A row this build does not know keeps
/// its place after the seven, so a newer engine's row is never hidden.
public func policyRowsInCatalogOrder(_ policy: PermissionPolicy) -> [PolicyCategory] {
    let known = PolicyCategoryID.catalogOrder.compactMap { policy.category($0) }
    let unknown = policy.categories.filter {
        !PolicyCategoryID.catalogOrder.contains($0.id)
    }
    return known + unknown
}

/// The choices one row's menu offers. An `invalid` row offers only Block,
/// the repair; every other row offers the four sendable choices.
public func policyChoiceOptions(for category: PolicyCategory) -> [PolicyChoice] {
    category.choice == .invalid ? [.block] : [.inherit, .allow, .ask, .block]
}

/// Whether one menu choice can be picked now. A loosening choice is shown
/// disabled until device proof lands; the current choice stays enabled,
/// since picking it again changes nothing.
public func policyChoiceIsEnabled(
    _ choice: PolicyChoice, for category: PolicyCategory
) -> Bool {
    if category.choice == .invalid {
        return choice == .block
    }
    return choice == category.choice || !isLoosening(category: category, newChoice: choice)
}

/// Whether any row has a loosening choice the menu shows disabled, which
/// is when the loosening footnote belongs under the list.
public func policyHasDisabledLoosening(_ policy: PermissionPolicy) -> Bool {
    policy.categories.contains { category in
        policyChoiceOptions(for: category).contains {
            !policyChoiceIsEnabled($0, for: category)
        }
    }
}

/// What a Default row means now, when the two modes resolve it
/// differently, e.g. "Asks in Ask Risky, allows in Full Auto". The words
/// come from the `effective` values the engine sent, never computed here.
/// Nil for a row that is not Default, or whose modes agree.
public func policyDefaultHint(for category: PolicyCategory, locale: Locale) -> String? {
    guard category.choice == .inherit,
        category.effective.askRisky != category.effective.fullAuto
    else { return nil }
    let format = policySentence("%1$@ in Ask Risky, %2$@ in Full Auto", locale: locale)
    return String(
        format: format,
        policyEffectVerb(category.effective.askRisky, locale: locale, capitalized: true),
        policyEffectVerb(category.effective.fullAuto, locale: locale, capitalized: false)
    )
}

/// One effect as the verb of a Default hint: allows, asks or blocks.
func policyEffectVerb(
    _ effect: PolicyEffect, locale: Locale, capitalized: Bool
) -> String {
    switch (effect, capitalized) {
    case (.allow, true): return policySentence("Allows", locale: locale)
    case (.allow, false): return policySentence("allows", locale: locale)
    case (.ask, true): return policySentence("Asks", locale: locale)
    case (.ask, false): return policySentence("asks", locale: locale)
    case (.block, true): return policySentence("Blocks", locale: locale)
    case (.block, false): return policySentence("blocks", locale: locale)
    }
}

/// The footnote under the policy list when a loosening choice is disabled,
/// and the sentence a `needs_device_proof` refusal shows.
public func policyLooseningFootnote(locale: Locale) -> String {
    policySentence(
        "Loosening needs Face ID or Touch ID on this device. Coming soon.", locale: locale
    )
}

/// The sentence a stale-revision (412) refusal shows after the reload.
public func policyStaleRevisionMessage(locale: Locale) -> String {
    policySentence(
        "Permissions changed on another device. Showing the latest.", locale: locale
    )
}

/// The line under an `invalid` row, whose only menu choice is Block.
public func policyInvalidMessage(locale: Locale) -> String {
    policySentence("Unreadable. Choose Block to repair.", locale: locale)
}

/// The line the Mac control row carries when it is effectively Allow in
/// either mode but the Accessibility grant is missing, so the allowance
/// cannot actually control the Mac.
public func policyAccessibilityOffMessage(locale: Locale) -> String {
    policySentence("Accessibility is off on your Mac", locale: locale)
}

/// Whether that warning belongs on the Mac control row. A missing policy
/// or grant report never warns: the row then shows only what is known.
public func policyShowsAccessibilityWarning(
    policy: PermissionPolicy?, permissions: Permissions?
) -> Bool {
    guard let desktop = policy?.category(.desktopControl),
        let permissions, permissions.accessibility != .granted
    else { return false }
    return desktop.effective.askRisky == .allow || desktop.effective.fullAuto == .allow
}

/// The macOS grant rows one surface shows. The phone never shows the
/// Automation row, which is always empty there; the Mac shows them all.
public func policyGrantRows(
    _ permissions: Permissions, showsAutomation: Bool
) -> [PermissionRow] {
    permissionRows(permissions).filter { showsAutomation || $0.pane != .automation }
}
