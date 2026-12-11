import SwiftUI

/// The macOS grant report under the policy rows of
/// `PermissionPolicyScreen`: the same rows on both surfaces, with the
/// System Settings button on the Mac and "Fix on your Mac" on the phone,
/// which never shows the Automation row.
extension PermissionPolicyScreen {

    @ViewBuilder
    var grantsSection: some View {
        if let permissions {
            MaxTheme.verbatim(
                policySentence("Mac permissions", locale: locale), style: .sectionHeader
            )
            .padding(.leading, MaxTheme.Spacing.screenMargin)
            .padding(.top, 12)
            card {
                let rows = policyGrantRows(
                    permissions, showsAutomation: surface == .mac
                )
                ForEach(rows) { row in
                    grantRow(row)
                    if row.id != rows.last?.id {
                        divider
                    }
                }
            }
            if surface == .phone {
                MaxTheme.verbatim(
                    policySentence(
                        "Grants are changed on the Mac, in System Settings → Privacy & Security.",
                        locale: locale
                    ),
                    style: .caption
                )
            }
        }
    }

    private func grantRow(_ row: PermissionRow) -> some View {
        let presentation = permissionStatusPresentation(for: row.status)
        return HStack(spacing: 12) {
            grantIcon(row.pane).image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(
                    width: MaxTheme.Spacing.rowIconSize,
                    height: MaxTheme.Spacing.rowIconSize
                )
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(row.title, style: .body)
                if row.pane.label != row.title {
                    MaxTheme.verbatim(row.pane.label, style: .rowSubtitle)
                }
            }
            Spacer(minLength: 8)
            grantTrailing(row, presentation: presentation)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 6)
    }

    @ViewBuilder
    private func grantTrailing(
        _ row: PermissionRow, presentation: PermissionStatusPresentation
    ) -> some View {
        VStack(alignment: .trailing, spacing: 4) {
            HStack(spacing: 6) {
                if presentation.showsDot {
                    Circle()
                        .fill(presentation.colorToken.color)
                        .frame(
                            width: MaxTheme.Spacing.sectionDotSize,
                            height: MaxTheme.Spacing.sectionDotSize
                        )
                        .accessibilityHidden(true)
                }
                MaxTheme.verbatim(
                    presentation.text, style: .body, color: presentation.colorToken
                )
            }
            switch surface {
            case .mac:
                if let url = row.pane.settingsURL {
                    Button {
                        openURL(url)
                    } label: {
                        MaxTheme.verbatim(
                            policySentence("Open System Settings", locale: locale),
                            style: .caption, color: .link
                        )
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(
                        String(
                            format: policySentence(
                                "Open System Settings for %@", locale: locale
                            ),
                            row.pane.label
                        )
                    )
                }
            case .phone:
                if row.status != .granted {
                    MaxTheme.verbatim(
                        policySentence("Fix on your Mac", locale: locale),
                        style: .caption
                    )
                }
            }
        }
    }

    private func grantIcon(_ pane: PermissionPane) -> MaxIcon {
        switch pane {
        case .accessibility: return .hand
        case .screenRecording: return .monitor
        case .automation: return .zap
        }
    }
}
