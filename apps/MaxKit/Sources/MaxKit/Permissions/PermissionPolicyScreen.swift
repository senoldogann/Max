import SwiftUI

/// Which surface the Permissions screen is on. The policy rows are the
/// same; the macOS grants below them differ: the Mac offers the System
/// Settings button, the phone only says to fix it on the Mac and never
/// shows the Automation row.
public enum PermissionPolicySurface: Sendable {
    case phone
    case mac
}

/// Settings → Permissions, the same screen on iPhone and Mac: the seven
/// policy rows in catalog order, each with a menu to tighten it, the
/// coming-soon rows under them, then the macOS grant report.
///
/// Tightening sends the PATCH with the current revision and shows the
/// policy the engine answers. A loosening choice is disabled in the menu
/// until device proof lands, with one footnote under the list. A stale
/// revision reloads the policy and says so; a `needs_device_proof`
/// refusal shows the footnote's sentence. iOS adds its settings header
/// and unavailable view around this; the Mac pane connects the client.
public struct PermissionPolicyScreen: View {

    let client: MaxClient
    let surface: PermissionPolicySurface

    @Environment(\.locale) var locale
    @Environment(\.openURL) var openURL
    @State private var policy: PermissionPolicy?
    @State var permissions: Permissions?
    @State private var failure: String?
    @State private var notice: String?
    @State private var changing: PolicyCategoryID?

    public init(client: MaxClient, surface: PermissionPolicySurface) {
        self.client = client
        self.surface = surface
    }

    public var body: some View {
        content
            .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
            .task { await load() }
            .accessibilityIdentifier("permission-policy-settings")
    }

    @ViewBuilder
    private var content: some View {
        if let policy {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    policyCard(policy)
                    if let notice {
                        MaxTheme.verbatim(notice, style: .caption)
                    }
                    if policyHasDisabledLoosening(policy) {
                        MaxTheme.verbatim(
                            policyLooseningFootnote(locale: locale), style: .caption
                        )
                        .accessibilityIdentifier("policy-loosening-footnote")
                    }
                    grantsSection
                }
                .padding(MaxTheme.Spacing.screenMargin)
                .frame(maxWidth: 560)
                .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.hidden)
        } else if let failure {
            errorView(failure)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityLabel(policySentence("Loading permissions", locale: locale))
        }
    }

    // MARK: - Policy rows

    private func policyCard(_ policy: PermissionPolicy) -> some View {
        let rows = policyRowsInCatalogOrder(policy)
        return card {
            ForEach(rows, id: \.id) { category in
                policyRow(category, revision: policy.revision)
                divider
            }
            ForEach(UpcomingPermissionArea.allCases, id: \.self) { area in
                upcomingRow(area)
                if area != UpcomingPermissionArea.allCases.last {
                    divider
                }
            }
        }
    }

    private func policyRow(_ category: PolicyCategory, revision: Int) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(
                    policyCategoryTitle(category.id, locale: locale), style: .body
                )
                ForEach(subtitles(for: category), id: \.self) { subtitle in
                    MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                }
            }
            Spacer(minLength: 8)
            choiceMenu(category, revision: revision)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 6)
        // A container keeps the menu's own identifier; on macOS the row's
        // identifier would otherwise replace it.
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("policy-row-\(category.id.rawValue)")
    }

    /// The lines under one row's title: the Default hint, the unreadable
    /// repair line, or the Accessibility warning on Mac control.
    private func subtitles(for category: PolicyCategory) -> [String] {
        var lines: [String] = []
        if let hint = policyDefaultHint(for: category, locale: locale) {
            lines.append(hint)
        }
        if category.choice == .invalid {
            lines.append(policyInvalidMessage(locale: locale))
        }
        if category.id == .desktopControl,
            policyShowsAccessibilityWarning(policy: policy, permissions: permissions)
        {
            lines.append(policyAccessibilityOffMessage(locale: locale))
        }
        return lines
    }

    private func choiceMenu(_ category: PolicyCategory, revision: Int) -> some View {
        Menu {
            ForEach(policyChoiceOptions(for: category), id: \.self) { choice in
                Button {
                    Task { await change(category, to: choice, revision: revision) }
                } label: {
                    HStack(spacing: 8) {
                        MaxTheme.verbatim(
                            policyChoiceLabel(choice, locale: locale), style: .body
                        )
                        if choice == category.choice {
                            MaxIcon.check.image
                                .renderingMode(.template)
                                .resizable()
                                .scaledToFit()
                                .frame(width: 16, height: 16)
                                .accessibilityHidden(true)
                        }
                    }
                }
                .disabled(!policyChoiceIsEnabled(choice, for: category))
                .accessibilityIdentifier("policy-choice-\(choice.rawValue)")
            }
        } label: {
            HStack(spacing: 4) {
                MaxTheme.verbatim(
                    policyChoiceLabel(category.choice, locale: locale), style: .body,
                    color: .textSecondary
                )
                MaxIcon.disclosure.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 14, height: 14)
                    .rotationEffect(.degrees(90))
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(changing != nil)
        .accessibilityLabel(policyCategoryTitle(category.id, locale: locale))
        .accessibilityValue(policyChoiceLabel(category.choice, locale: locale))
        // The current choice is part of the identifier, so a test reads the
        // row's state without matching a localized label.
        .accessibilityIdentifier(
            "policy-choice-menu-\(category.id.rawValue)-\(category.choice.rawValue)"
        )
    }

    private func upcomingRow(_ area: UpcomingPermissionArea) -> some View {
        HStack(spacing: 12) {
            MaxTheme.verbatim(
                upcomingPermissionTitle(area, locale: locale), style: .body,
                color: .textTertiary
            )
            Spacer(minLength: 8)
            MaxTheme.verbatim(
                policyComingSoonLabel(locale: locale), style: .body, color: .textTertiary
            )
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("policy-coming-soon-\(area.rawValue)")
    }

    // MARK: - Loading and changing

    private func load() async {
        do {
            policy = try await client.policy()
            failure = nil
        } catch {
            if !Task.isCancelled {
                failure = error.localizedDescription
            }
        }
        // The grant report is read on its own: a failure there never hides
        // the policy rows, it only leaves the grants section out.
        if let report = try? await client.permissions() {
            permissions = report
        }
    }

    private func change(
        _ category: PolicyCategory, to choice: PolicyChoice, revision: Int
    ) async {
        guard choice != category.choice, changing == nil else { return }
        changing = category.id
        defer { changing = nil }
        do {
            policy = try await client.setPolicyChoice(
                choice, for: category.id, revision: revision
            )
            notice = nil
        } catch let error as MaxClientError {
            await handleChangeFailure(error)
        } catch {
            if !Task.isCancelled {
                notice = error.localizedDescription
            }
        }
    }

    private func handleChangeFailure(_ error: MaxClientError) async {
        guard case .policy(let refusal) = error else {
            notice = error.localizedDescription
            return
        }
        switch refusal.reason {
        case .staleRevision:
            if let latest = try? await client.policy() {
                policy = latest
            }
            notice = policyStaleRevisionMessage(locale: locale)
        case .needsDeviceProof:
            // The footnote already says this when a loosening choice is
            // disabled; only add the sentence when it is not on screen.
            if let policy, policyHasDisabledLoosening(policy) {
                notice = nil
            } else {
                notice = policyLooseningFootnote(locale: locale)
            }
        case .unknownCategory, .unknownChoice, .preconditionRequired, .unexpected:
            notice = error.localizedDescription
        }
    }

    private func errorView(_ failure: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.verbatim(failure, style: .body, color: .destructive)
                .textSelection(.enabled)
            Button {
                Task { await load() }
            } label: {
                MaxTheme.verbatim(
                    policySentence("Try again", locale: locale), style: .body
                )
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.vertical, 10)
                .background(MaxTheme.ColorToken.surface.color, in: Capsule())
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(MaxTheme.Spacing.screenMargin)
    }

    // MARK: - Pieces

    func card<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        VStack(spacing: 0) {
            content()
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    var divider: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
            .padding(.leading, MaxTheme.Spacing.screenMargin)
    }
}
