import MaxKit
import SwiftUI

/// The one-time explanation shown after pairing, before the system
/// notification prompt: why Max wants to notify, a button that raises the
/// prompt, and a close button that means never ask again.
struct PushExplanationRow: View {
    /// The small table with this row's four sentences. They live outside
    /// the app's main catalog for the same reason as `UpdateMessages`:
    /// the main catalog is too large for the upload path this branch uses,
    /// so a feature keeps its own table.
    private let table = "PushMessages"

    let onTurnOn: () -> Void
    let onDismiss: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            MaxRowTile(icon: .bell, tint: .textPrimary)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(
                    LocalizedStringResource("Notifications", table: table),
                    style: .rowTitle
                )
                MaxTheme.text(
                    LocalizedStringResource(
                        "Max can notify you when it needs your approval or finishes work.",
                        table: table
                    ),
                    style: .rowSubtitle
                )
            }
            Spacer(minLength: 0)
            Button {
                onTurnOn()
            } label: {
                MaxTheme.text(
                    LocalizedStringResource("Turn on", table: table),
                    style: .namePill,
                    color: .background
                )
                    .padding(.horizontal, 14)
                    .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                    .background(
                        MaxTheme.ColorToken.userBubble.color, in: Capsule()
                    )
            }
            .buttonStyle(.plain)
            CircleIconButton(
                icon: .close,
                label: String(localized: "Dismiss notifications", table: table),
                diameter: MaxTheme.Spacing.minTouchTarget
            ) {
                onDismiss()
            }
        }
        .padding(12)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, MaxTheme.Spacing.chromeTopPadding)
    }
}
