import SwiftUI
import MaxKit

/// Settings: a centered title with a close circle, then grouped `surface` cards of 60 pt rows
/// with a leading outline icon and a trailing chevron.
struct SettingsSheet: View {

    struct SettingsRow: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let icon: MaxIcon
    }

    @Environment(\.dismiss) private var dismiss

    private let groups: [[SettingsRow]] = [
        [
            SettingsRow(title: "Connectors", icon: .plug),
            SettingsRow(title: "Devices", icon: .smartphone),
            SettingsRow(title: "Usage", icon: .wallet),
            SettingsRow(title: "Credentials", icon: .keyRound),
        ],
        [
            SettingsRow(title: "Permissions", icon: .hand),
            SettingsRow(title: "Channels", icon: .chat),
            SettingsRow(title: "Notifications", icon: .bell),
            SettingsRow(title: "Appearance", icon: .brush),
        ],
        [
            SettingsRow(title: "Browser", icon: .globe),
            SettingsRow(title: "App lock", icon: .scanFace),
            SettingsRow(title: "Schedules", icon: .alarmClock),
            SettingsRow(title: "Data controls", icon: .lock),
        ],
    ]

    var body: some View {
        ScrollView {
            VStack(spacing: MaxTheme.Spacing.sectionGap) {
                header
                ForEach(groups.indices, id: \.self) { index in
                    card(rows: groups[index])
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
    }

    private var header: some View {
        ZStack {
            MaxTheme.text("Settings", style: .sheetTitle)
            HStack {
                CircleIconButton(icon: .close, label: "Close settings") {
                    dismiss()
                }
                Spacer()
            }
        }
    }

    private func card(rows: [SettingsRow]) -> some View {
        VStack(spacing: 0) {
            ForEach(rows) { row in
                Button {
                    // Every settings screen lands with its own task.
                } label: {
                    HStack(spacing: 12) {
                        row.icon.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                            .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                        MaxTheme.text(row.title, style: .body)
                        Spacer(minLength: 8)
                        MaxIcon.disclosure.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 16, height: 16)
                            .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    }
                    .frame(minHeight: 60)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .contentShape(Rectangle())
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
}
