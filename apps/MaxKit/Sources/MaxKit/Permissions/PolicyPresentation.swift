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
/// its place after the eight, so a newer engine's row is never hidden.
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

/// Whether this device can sign a loosening right now, and if not, why
/// not. Signing needs a stored proof key: on the phone the one pairing
/// enrolled, on the Mac the one local enrollment stored. A Mac without
/// Touch ID can never hold one; a locked device holds one it cannot
/// read yet, which is not unenrolled.
public enum PolicyLooseningAvailability: Equatable, Sendable {
    case canSign
    case unenrolled
    case touchIDUnavailable
    case deviceLocked
    case unavailable
}

/// The availability one surface, key presence and biometric check mean.
public func policyLooseningAvailability(
    surface: PermissionPolicySurface,
    keyPresence: DeviceProofKeyPresence,
    biometricsAvailable: Bool
) -> PolicyLooseningAvailability {
    if surface == .mac, !biometricsAvailable {
        return .touchIDUnavailable
    }
    switch keyPresence {
    case .present: return .canSign
    case .absent: return .unenrolled
    case .locked: return .deviceLocked
    case .unavailable: return .unavailable
    }
}

/// Whether one menu choice can be picked now. A loosening choice needs
/// a device that can sign its proof; tightening and the current choice
/// stay enabled, since picking the current one changes nothing. While
/// Never ask is on, only the Block choice stays editable, in both
/// directions (task 830); every other move is locked until it goes off.
public func policyChoiceIsEnabled(
    _ choice: PolicyChoice, for category: PolicyCategory,
    availability: PolicyLooseningAvailability, neverAsk: Bool = false
) -> Bool {
    if category.choice == .invalid {
        return choice == .block
    }
    if neverAskLocksChoice(from: category.choice, to: choice, neverAsk: neverAsk) {
        return false
    }
    if choice == category.choice || !isLoosening(category: category, newChoice: choice) {
        return true
    }
    return availability == .canSign
}

/// Whether any row has a loosening choice the menu shows disabled, which
/// is when the loosening footnote belongs under the list.
public func policyHasDisabledLoosening(
    _ policy: PermissionPolicy, availability: PolicyLooseningAvailability
) -> Bool {
    policy.categories.contains { category in
        policyChoiceOptions(for: category).contains {
            !policyChoiceIsEnabled($0, for: category, availability: availability)
        }
    }
}

/// The exact change the biometric prompt names for one loosening, e.g.
/// "Change Payment from Ask to Allow": the category and both choices,
/// so the owner approves this change and no other.
public func policyLooseningPromptReason(
    category: PolicyCategoryID, from old: PolicyChoice, to new: PolicyChoice,
    locale: Locale
) -> String {
    String(
        format: policySentence("Change %1$@ from %2$@ to %3$@", locale: locale),
        policyCategoryTitle(category, locale: locale),
        policyChoiceLabel(old, locale: locale),
        policyChoiceLabel(new, locale: locale)
    )
}

/// The one footer under the policy rows that says what Default means:
/// it follows each chat's mode, which asks before the five risky kinds
/// of action (`PolicyCategoryID.isRisky`) or allows everything.
public func policyDefaultFootnote(locale: Locale) -> String {
    policySentence(
        "Default follows each chat’s mode. In “Ask before risky actions”, Max asks before payments, sending, deleting, changing system settings and running commands, and allows the rest. In “Full Auto”, it allows everything set to Default, except in a chat that has read outside content, where Max asks before saving to memory, goals or schedules and before running commands.",
        locale: locale
    )
}

/// The footnote under the policy list when a loosening choice is
/// disabled, and the sentence a `needs_device_proof` refusal shows:
/// the section 5 words for why this device cannot sign. Nil when it
/// can, since then no loosening choice is disabled for want of proof.
public func policyLooseningFootnote(
    availability: PolicyLooseningAvailability, locale: Locale
) -> String? {
    switch availability {
    case .canSign:
        return nil
    case .unenrolled:
        return deviceProofFailureText(.unenrolled, locale: locale)
    case .touchIDUnavailable:
        return touchIDUnavailableText(locale: locale)
    case .deviceLocked:
        return deviceProofFailureText(.deviceLocked, locale: locale)
    case .unavailable:
        return deviceProofFailureText(.notAvailable, locale: locale)
    }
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
/// The phone's Esc-stop row is read-only and says granting happens on
/// the Mac, in place of the Mac row's own detail.
public func policyGrantRows(
    _ permissions: Permissions, surface: PermissionPolicySurface, appNames: [String: String]
) -> [PermissionRow] {
    let rows = permissionRows(permissions, appNames: appNames)
    switch surface {
    case .mac: return rows
    case .phone:
        return rows.filter { $0.pane != .automation }.map { row in
            guard row.pane == .inputMonitoring else { return row }
            return row.withDetail(
                String(
                    localized: "Press Esc twice to stop Max. Granting happens on your Mac.",
                    table: "Permissions", bundle: .module
                )
            )
        }
    }
}

/// Whether the stored per-site Web rules section shows: only once a
/// rule exists, since the card is where the first one is made and an
/// empty section would promise a way to add one here.
public func policyShowsSiteRules(_ policy: PermissionPolicy) -> Bool {
    !policy.siteRules.isEmpty
}

/// Whether a refused change means the screen's policy is out of date
/// and reloads instead of only reporting: a stale revision, or a rule
/// another device already removed.
public func policyRefusalReloads(_ reason: PolicyFailure.Reason) -> Bool {
    reason == .staleRevision || reason == .unknownSiteRule
}

/// The header over the stored per-site Web rules.
public func policySiteRulesHeader(locale: Locale) -> String {
    policySentence("Always allowed sites", locale: locale)
}

/// The line under the rules: the allowance is the exact site only, so
/// a subdomain or the other scheme still asks.
public func policySiteRulesFooter(locale: Locale) -> String {
    policySentence(
        "Max opens these exact sites without asking. Subdomains still ask, and http and https are separate.",
        locale: locale
    )
}

/// The button that removes one stored rule.
public func policySiteRuleRemoveLabel(locale: Locale) -> String {
    policySentence("Remove", locale: locale)
}

/// The Remove button's accessibility label, naming the exact site it
/// removes so two rows never read the same.
public func policySiteRuleRemoveAccessibilityLabel(
    _ rule: SiteRule, locale: Locale
) -> String {
    String(
        format: policySentence("Remove %@", locale: locale), rule.site
    )
}

/// The notice when the engine's version answer lists no
/// `always_allow_site`, so no removal request was sent at all.
public func policySiteRuleRemoveUnavailableMessage(locale: Locale) -> String {
    policySentence(
        "Max can't remove this site right now. Update Max, then try again.",
        locale: locale
    )
}

/// The Never ask switch's title (task 830).
public func neverAskTitle(locale: Locale) -> String {
    policySentence("Never ask", locale: locale)
}

/// The pill's words while the mode is unverified (task 933).
public func neverAskCheckingTitle(locale: Locale) -> String {
    policySentence("Never ask: checking", locale: locale)
}

/// The line under the switch: what the mode does, and its one limit.
public func neverAskDetail(locale: Locale) -> String {
    policySentence(
        "Max runs everything without asking first. Block still blocks.",
        locale: locale
    )
}

/// The footer under the rows while the mode is on.
public func neverAskFooter(locale: Locale) -> String {
    policySentence(
        "Never ask is on, so Ask runs as Allow and only Block can be changed below. Block still blocks. Turn Never ask off to restore the rows exactly as shown.",
        locale: locale
    )
}

/// The confirmation sheet's title, and the words the biometric prompt
/// names for the same change.
public func neverAskConfirmTitle(locale: Locale) -> String {
    policySentence("Turn on Never ask", locale: locale)
}

/// The confirmation sheet's body (see `docs/never-ask.md`).
public func neverAskConfirmBody(locale: Locale) -> String {
    policySentence(
        "Max will stop asking before every action, including payments, sending, deleting, running commands, reading your clipboard and uploading files — even when an instruction may have come from a web page. Block still blocks. Actions already waiting for approval may continue immediately. Turning it off later restores these rows as shown; it does not undo anything Max already did. Max may still stop when it needs something only you have, like a password or a login step.",
        locale: locale
    )
}

/// The confirmation sheet's confirm button.
public func neverAskTurnOnLabel(locale: Locale) -> String {
    policySentence("Turn on", locale: locale)
}

/// Why a Mac without Touch ID cannot turn the mode on, and where to
/// turn it on instead.
public func neverAskMacUnavailableMessage(locale: Locale) -> String {
    policySentence(
        "Never ask can’t be turned on from this Mac because Touch ID is not available. Turn it on from your iPhone.",
        locale: locale
    )
}
