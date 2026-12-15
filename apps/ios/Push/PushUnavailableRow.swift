import MaxKit
import SwiftUI

/// The row shown instead of the permission prompt when the Mac reports it
/// cannot send pushes: why no push will arrive, with a close button that
/// hides it until the next start. It never asks for permission, since
/// permission would promise notifications the Mac cannot send.
struct PushUnavailableRow: View {
    /// The small table with this row's sentences. It lives outside the
    /// app's main catalog for the same reason as `PushExplanationRow`:
    /// the main catalog is too large for the upload path this branch uses,
    /// so a feature keeps its own table.
    private let table = "PushMessages"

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
                        "Notifications are off on your Mac, so Max cannot push to this iPhone.",
                        table: table
                    ),
                    style: .rowSubtitle
                )
            }
            Spacer(minLength: 0)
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
