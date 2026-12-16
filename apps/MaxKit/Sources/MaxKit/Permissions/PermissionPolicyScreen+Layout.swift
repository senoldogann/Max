import SwiftUI

/// The two layouts of the loaded Permissions screen. The phone uses the
/// iOS settings look: grouped `surface` cards on `surfaceMuted`. The Mac
/// uses a grouped form, so this pane looks like every other pane of the
/// Settings window, with Mac-sized rows and native pop-up menus.
extension PermissionPolicyScreen {

    @ViewBuilder
    func loadedLayout(_ policy: PermissionPolicy) -> some View {
        #if os(macOS)
        macLayout(policy)
        #else
        phoneLayout(policy)
        #endif
    }

    private var policyHeader: String {
        policySentence("What Max may do", locale: locale)
    }

    private var siteRulesHeader: String {
        policySiteRulesHeader(locale: locale)
    }

    private var grantsHeader: String {
        policySentence("Mac permissions", locale: locale)
    }

    // MARK: - Mac

    #if os(macOS)
    private func macLayout(_ policy: PermissionPolicy) -> some View {
        Form {
            if showsNeverAskSwitch {
                Section {
                    neverAskRow(policy)
                }
            }
            Section {
                ForEach(policyRowsInCatalogOrder(policy), id: \.id) { category in
                    macPolicyRow(category, revision: policy.revision)
                }
            } header: {
                Text(verbatim: policyHeader)
            } footer: {
                policyFooter
            }
            if policyShowsSiteRules(policy) {
                Section {
                    ForEach(policy.siteRules, id: \.site) { rule in
                        macSiteRuleRow(rule, revision: policy.revision)
                    }
                } header: {
                    Text(verbatim: siteRulesHeader)
                } footer: {
                    siteRulesFooter
                }
            }
            Section {
                if let permissions {
                    ForEach(policyGrantRows(permissions, surface: surface, appNames: appNames)) { row in
                        macGrantRow(row)
                    }
                }
                // The microphone is this app's own grant, read locally
                // beside MaxAgent's (task 870).
                MacMicrophonePermissionRow()
            } header: {
                Text(verbatim: grantsHeader)
            }
        }
        .formStyle(.grouped)
    }

    private func macPolicyRow(_ category: PolicyCategory, revision: Int) -> some View {
        // The empty icon column keeps policy text on the grant rows'
        // inset (16 pt glyph + 10 pt gap) instead of 26 pt left of it.
        HStack(spacing: 10) {
            Color.clear
                .frame(width: MaxTheme.Spacing.smallIconSize, height: 1)
                .accessibilityHidden(true)
            policyRowText(category)
            Spacer(minLength: 12)
            if changing == category.id {
                ProgressView().controlSize(.small)
            }
            choiceMenuAccessibility(
                Menu {
                    choiceMenuItems(category, revision: revision)
                } label: {
                    Text(verbatim: policyChoiceLabel(category.choice, locale: locale))
                }
                .menuStyle(.button)
                .maxPointerCursor()
                .fixedSize(),
                category: category
            )
        }
        .opacity(neverAskDims(category) ? 0.55 : 1)
        // A container keeps the menu's own identifier; on macOS the row's
        // identifier would otherwise replace it.
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("policy-row-\(category.id.rawValue)")
    }

    private func macSiteRuleRow(_ rule: SiteRule, revision: Int) -> some View {
        HStack(spacing: 12) {
            siteRuleText(rule)
            Spacer(minLength: 12)
            siteRuleRemoveButton(rule, revision: revision)
                .buttonStyle(.bordered)
                .controlSize(.small)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("policy-site-rule-\(rule.scheme)-\(rule.host)")
    }

    private func macGrantRow(_ row: PermissionRow) -> some View {
        HStack(spacing: 10) {
            grantIcon(row.pane).view(size: MaxTheme.Spacing.smallIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            grantText(row)
            Spacer(minLength: 12)
            grantStatus(row)
            // Full Disk Access names MaxAgent, inside the bundle: one
            // click shows it in Finder to drag into the list (task 870).
            if row.pane == .fullDiskAccess, row.showsSettingsButton {
                ShowMaxAgentInFinderButton(
                    accessibilityIdentifier: "permission-row-\(row.id)-show-agent"
                )
            }
            macGrantControl(row)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("permission-row-\(row.id)")
    }

    /// A missing grant's one way forward (task 870): the click asks
    /// macOS first, so the prompt shows or MaxAgent registers in the
    /// pane, then opens that pane when a switch still needs flipping
    /// there. Full Disk Access cannot be asked for; its button opens
    /// the pane beside the Finder reveal.
    @ViewBuilder
    private func macGrantControl(_ row: PermissionRow) -> some View {
        if row.showsSettingsButton {
            if askingRowID == row.id {
                ProgressView().controlSize(.small)
                    .accessibilityLabel(macGrantButtonLabel(row))
            } else {
                Button(
                    row.status == .notAsked && PermissionRequestKind(pane: row.pane) != nil
                        ? String(localized: "Allow…", table: "Permissions", bundle: .module)
                        : policySentence("Open System Settings", locale: locale)
                ) {
                    if let kind = PermissionRequestKind(pane: row.pane) {
                        Task { await askGrant(row, kind: kind) }
                    } else if let url = row.pane.settingsURL {
                        openURL(url)
                    }
                }
                .buttonStyle(.bordered)
                .maxPointerCursor()
                .controlSize(.small)
                .disabled(askingRowID != nil)
                .accessibilityLabel(macGrantButtonLabel(row))
                .accessibilityIdentifier("permission-row-\(row.id)-grant")
            }
        }
    }

    private func macGrantButtonLabel(_ row: PermissionRow) -> String {
        if row.status == .notAsked, PermissionRequestKind(pane: row.pane) != nil {
            return String(
                format: String(
                    localized: "Allow %@ access", table: "Permissions", bundle: .module
                ),
                row.pane.label
            )
        }
        return String(
            format: policySentence("Open System Settings for %@", locale: locale),
            row.pane.label
        )
    }
    #endif

    // MARK: - Phone

    #if os(iOS)
    private func phoneLayout(_ policy: PermissionPolicy) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                if showsNeverAskSwitch {
                    phoneCard {
                        neverAskRow(policy)
                            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
                            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                            .padding(.vertical, 8)
                    }
                    .padding(.bottom, 16)
                }
                phoneHeader(policyHeader)
                let rows = policyRowsInCatalogOrder(policy)
                phoneCard {
                    ForEach(rows, id: \.id) { category in
                        phonePolicyRow(category, revision: policy.revision)
                        if category.id != rows.last?.id {
                            PermissionPhoneDivider()
                        }
                    }
                }
                policyFooter
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                if policyShowsSiteRules(policy) {
                    phoneSiteRules(policy)
                }
                if let permissions {
                    phoneGrants(permissions)
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
    }

    @ViewBuilder
    private func phoneSiteRules(_ policy: PermissionPolicy) -> some View {
        phoneHeader(siteRulesHeader)
            .padding(.top, 16)
        phoneCard {
            ForEach(policy.siteRules, id: \.site) { rule in
                phoneSiteRuleRow(rule, revision: policy.revision)
                if rule.site != policy.siteRules.last?.site {
                    PermissionPhoneDivider()
                }
            }
        }
        siteRulesFooter
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    private func phoneSiteRuleRow(_ rule: SiteRule, revision: Int) -> some View {
        HStack(spacing: 12) {
            siteRuleText(rule)
            Spacer(minLength: 8)
            siteRuleRemoveButton(rule, revision: revision)
                .buttonStyle(.plain)
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 8)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("policy-site-rule-\(rule.scheme)-\(rule.host)")
    }

    @ViewBuilder
    private func phoneGrants(_ permissions: Permissions) -> some View {
        phoneHeader(grantsHeader)
            .padding(.top, 16)
        let rows = policyGrantRows(permissions, surface: surface, appNames: appNames)
        phoneCard {
            ForEach(rows) { row in
                phoneGrantRow(row)
                if row.id != rows.last?.id {
                    PermissionPhoneDivider()
                }
            }
        }
        MaxTheme.verbatim(
            policySentence(
                "Grants are changed on the Mac, in System Settings → Privacy & Security.",
                locale: locale
            ),
            style: .caption
        )
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    private func phonePolicyRow(_ category: PolicyCategory, revision: Int) -> some View {
        HStack(spacing: 12) {
            policyRowText(category)
            Spacer(minLength: 8)
            choiceMenuAccessibility(
                Menu {
                    choiceMenuItems(category, revision: revision)
                } label: {
                    phoneMenuLabel(category)
                }
                .buttonStyle(.plain),
                category: category
            )
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 8)
        .opacity(neverAskDims(category) ? 0.55 : 1)
        // A container keeps the menu's own identifier.
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("policy-row-\(category.id.rawValue)")
    }

    /// The current choice and the up-down glyph of a pop-up, or a spinner
    /// while a change to this row is on its way.
    private func phoneMenuLabel(_ category: PolicyCategory) -> some View {
        HStack(spacing: 4) {
            MaxTheme.verbatim(
                policyChoiceLabel(category.choice, locale: locale), style: .body,
                color: .textSecondary
            )
            if changing == category.id {
                ProgressView().controlSize(.small)
            } else {
                MaxIcon.chevronsUpDown.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
        .contentShape(Rectangle())
    }

    private func phoneGrantRow(_ row: PermissionRow) -> some View {
        HStack(spacing: 12) {
            grantIcon(row.pane).view(size: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            grantText(row)
            Spacer(minLength: 8)
            grantStatus(row)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("permission-row-\(row.id)")
    }

    private func phoneHeader(_ title: String) -> some View {
        MaxTheme.verbatim(title, style: .sectionHeader)
            .padding(.leading, MaxTheme.Spacing.screenMargin)
    }

    private func phoneCard<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        VStack(spacing: 0) {
            content()
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    #endif
}

#if os(iOS)
/// The hairline between two rows of one phone card: one pixel at any scale, inset
/// 16 pt from both edges, the same line the Appearance page draws (task 217).
private struct PermissionPhoneDivider: View {
    @Environment(\.displayScale) private var displayScale

    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1 / displayScale)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .accessibilityHidden(true)
    }
}
#endif
