import SwiftUI

/// Settings: a centered title with a close circle, then grouped `surface` cards of 60 pt rows
/// with a leading outline icon and a trailing chevron.
struct SettingsSheet: View {

    struct Row: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let icon: MaxIcon
    }

    @Environment(\.dismiss) private var dismiss

    private let groups: [[Row]] = [
        [
            Row(title: "Connectors", icon: .plug),
            Row(title: "Devices", icon: .smartphone),
            Row(title: "Usage", icon: .wallet),
            Row(title: "Credentials", icon: .keyRound),
        ],
        [
            Row(title: "Permissions", icon: .hand),
            Row(title: "Channels", icon: .chat),
            Row(title: "Notifications", icon: .bell),
            Row(title: "Appearance", icon: .brush),
        ],
        [
            Row(title: "Browser", icon: .globe),
            Row(title: "App lock", icon: .scanFace),
            Row(title: "Schedules", icon: .alarmClock),
            Row(title: "Data controls", icon: .lock),
        ],
    ]

    var body: some View {
        ScrollView {
            VStack(spacing: MaxTheme.Spacing.sectionGap) {
                header
                ForEach(Array(groups.enumerated()), id: \.offset) { group in
                    card(rows: group.element)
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

    private func card(rows: [Row]) -> some View {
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
                    .frame(height: 60)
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
