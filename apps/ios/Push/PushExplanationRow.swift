import MaxKit
import SwiftUI

/// The one-time explanation shown after pairing, before the system
/// notification prompt: why Max wants to notify, a button that raises the
/// prompt, and a close button that means never ask again.
struct PushExplanationRow: View {
    let onTurnOn: () -> Void
    let onDismiss: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            RowTile(icon: .bell, tint: .textPrimary)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text("Notifications", style: .rowTitle)
                MaxTheme.text(
                    "Max can notify you when it needs your approval or finishes work.",
                    style: .rowSubtitle
                )
            }
            Spacer(minLength: 0)
            Button {
                onTurnOn()
            } label: {
                MaxTheme.text("Turn on", style: .namePill, color: .background)
                    .padding(.horizontal, 14)
                    .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                    .background(
                        MaxTheme.ColorToken.userBubble.color, in: Capsule()
                    )
            }
            .buttonStyle(.plain)
            CircleIconButton(
                icon: .close,
                label: String(localized: "Dismiss notifications"),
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
