import SwiftUI

/// The pieces of one Permissions row both layouts share: the title and
/// its lines, the choice menu's items, a grant's status and its icon.
extension PermissionPolicyScreen {

    /// The title and the lines under it: what the row covers, then any
    /// warning.
    func policyRowText(_ category: PolicyCategory) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            MaxTheme.verbatim(policyCategoryTitle(category.id, locale: locale), style: .body)
            if let detail = detail(for: category) {
                MaxTheme.verbatim(detail, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // A warning reads as one, not as more of the description.
            ForEach(warnings(for: category), id: \.self) { line in
                MaxTheme.verbatim(line, style: .caption, color: .destructiveText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The choices one row's menu offers, with a check on the current one.
    func choiceMenuItems(_ category: PolicyCategory, revision: Int) -> some View {
        ForEach(policyChoiceOptions(for: category), id: \.self) { choice in
            Button {
                Task { await change(category, to: choice, revision: revision) }
            } label: {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(policyChoiceLabel(choice, locale: locale), style: .body)
                    if choice == category.choice {
                        MaxIcon.check.view(size: 16)
                            .accessibilityHidden(true)
                    }
                }
            }
            .disabled(
                !policyChoiceIsEnabled(
                    choice, for: category, availability: availability,
                    neverAsk: policy?.neverAsk ?? false
                )
            )
            .accessibilityIdentifier("policy-choice-\(choice.rawValue)")
        }
    }

    /// The accessibility and the identifier every choice menu carries: the
    /// current choice is part of the identifier, so a test reads the row's
    /// state without matching a localized label.
    func choiceMenuAccessibility<Content: View>(
        _ menu: Content, category: PolicyCategory
    ) -> some View {
        menu
            .disabled(changing != nil || removing != nil || changingNeverAsk)
            .accessibilityLabel(policyCategoryTitle(category.id, locale: locale))
            .accessibilityValue(policyChoiceLabel(category.choice, locale: locale))
            .accessibilityIdentifier(
                "policy-choice-menu-\(category.id.rawValue)-\(category.choice.rawValue)"
            )
    }

    /// One stored per-site Web rule, as the exact site it allows.
    func siteRuleText(_ rule: SiteRule) -> some View {
        MaxTheme.verbatim(rule.site, style: .body)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// The button that removes one stored rule, a spinner while its
    /// removal is on its way. Each layout styles it; the label names
    /// the exact site, so two rows never read the same.
    func siteRuleRemoveButton(_ rule: SiteRule, revision: Int) -> some View {
        Button {
            Task { await remove(rule, revision: revision) }
        } label: {
            if removing == rule {
                ProgressView().controlSize(.small)
            } else {
                MaxTheme.verbatim(policySiteRuleRemoveLabel(locale: locale), style: .body)
            }
        }
        .disabled(removing != nil || changing != nil || changingNeverAsk)
        .accessibilityLabel(policySiteRuleRemoveAccessibilityLabel(rule, locale: locale))
        .accessibilityIdentifier("policy-site-rule-remove-\(rule.scheme)-\(rule.host)")
    }

    /// The line under the stored rules: the allowance is the exact
    /// site only.
    var siteRulesFooter: some View {
        MaxTheme.verbatim(policySiteRulesFooter(locale: locale), style: .caption)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("policy-site-rules-footer")
    }

    /// A grant's title and what it lets Max do.
    func grantText(_ row: PermissionRow) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            MaxTheme.verbatim(row.title, style: .body)
            MaxTheme.verbatim(row.detail, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// A grant's status: the dot that carries its color, then its words.
    func grantStatus(_ row: PermissionRow) -> some View {
        PermissionStatusLabel(presentation: row.statusPresentation)
    }

    func grantIcon(_ pane: PermissionPane) -> MaxIcon {
        switch pane {
        case .accessibility: return .hand
        case .screenRecording: return .monitor
        case .automation: return .zap
        case .contacts: return .list
        case .fullDiskAccess: return .chat
        case .inputMonitoring: return .zap
        case .calendar: return .calendar
        case .reminders: return .listChecks
    case .microphone: return .microphone
        }
    }

    /// The footer under the policy rows: what Default means, the last
    /// change's notice, and why loosening is off on this device.
    var policyFooter: some View {
        VStack(alignment: .leading, spacing: 6) {
            if policy?.neverAsk == true {
                MaxTheme.verbatim(neverAskFooter(locale: locale), style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("policy-never-ask-footer")
            }
            MaxTheme.verbatim(policyDefaultFootnote(locale: locale), style: .caption)
                .fixedSize(horizontal: false, vertical: true)
            if let notice {
                MaxTheme.verbatim(notice, style: .caption, color: .textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let looseningFootnote {
                MaxTheme.verbatim(looseningFootnote, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("policy-loosening-footnote")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A failed first load: the shared failure state with its retry.
    func failureLayout(_ failure: String) -> some View {
        ScrollView {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load permissions", table: "Permissions"), failure: failure,
                action: MaxStateAction(
                    title: localized("Try again", table: "Shared"), isRunning: isLoading,
                    perform: { Task { await load() } }
                )
            )
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        }
    }
}
