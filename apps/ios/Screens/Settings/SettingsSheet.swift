import SwiftUI
import MaxKit

/// Settings: a centered title with a close circle on the right, then grouped `surface` cards
/// of 60 pt rows with a leading outline icon and a trailing chevron.
///
/// The sheet is `surfaceMuted`, so the white cards stand out. See `docs/design.md`, "Settings".
/// Appearance and Permissions push their screens (Permissions on the connection); a row with no screen
/// yet pushes a placeholder page.
struct SettingsSheet: View {

    let connection: IOSConnection
    /// Called after this iPhone unpairs itself in Devices.
    let onUnpaired: () -> Void

    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: MaxTheme.Spacing.sectionGap) {
                    header
                    ForEach(SettingsCatalog.groups.indices, id: \.self) { index in
                        card(rows: SettingsCatalog.groups[index])
                    }
                }
                .padding(MaxTheme.Spacing.screenMargin)
            }
            .scrollIndicators(.hidden)
            .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(for: SettingsItem.self) { item in
                switch item.id {
                case "Appearance":
                    AppearanceSettingsView()
                case "Permissions":
                    PermissionsSettingsView(connection: connection)
                case "Devices":
                    DevicesSettingsView(connection: connection, onUnpaired: onUnpaired)
                default:
                    SettingsPlaceholderView(item: item)
                }
            }
        }
    }

    private var header: some View {
        ZStack {
            MaxTheme.text("Settings", style: .sheetTitle)
            HStack {
                Spacer()
                CircleIconButton(icon: .close, label: String(localized: "Close settings"), diameter: 44) {
                    dismiss()
                }
            }
        }
    }

    private func card(rows: [SettingsItem]) -> some View {
        VStack(spacing: 0) {
            ForEach(rows) { row in
                NavigationLink(value: row) {
                    rowContent(row)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(row.title)
                if row.id != rows.last?.id {
                    RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
                }
            }
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private func rowContent(_ row: SettingsItem) -> some View {
        HStack(spacing: 12) {
            row.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
            MaxTheme.verbatim(row.title, style: .body)
            Spacer(minLength: 8)
            MaxIcon.disclosure.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                .accessibilityHidden(true)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .contentShape(Rectangle())
    }
}

/// The page a settings row opens until its screen exists: the row's title and one line.
struct SettingsPlaceholderView: View {

    let item: SettingsItem

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim(item.title, style: .screenTitle)
            MaxTheme.text(
                "This screen is not built yet.",
                style: .body,
                color: .textSecondary
            )
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(MaxTheme.Spacing.screenMargin)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
        .navigationTitle(item.title)
        .navigationBarTitleDisplayMode(.inline)
        .accessibilityElement(children: .contain)
    }
}
