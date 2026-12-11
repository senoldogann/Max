import SwiftUI
import MaxKit

/// One row of Settings → Devices: the device's glyph, its name, the phone's
/// words for it (`phoneDeviceSubtitle`), and a trailing options button whose
/// menu renames it. A long press opens the same menu.
struct DeviceSettingsRow: View {
    let device: Device
    let onRename: () -> Void

    var body: some View {
        let presentation = deviceRowPresentation(
            for: device, now: Date(), calendar: .current, locale: .current
        )
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            SettingsRowIcon(presentation.icon)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(presentation.nameText, style: .body)
                    .lineLimit(1)
                MaxTheme.verbatim(
                    phoneDeviceSubtitle(
                        for: device, now: Date(), calendar: .current, locale: .current
                    ),
                    style: .rowSubtitle
                )
                .lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            Menu {
                actions
            } label: {
                MaxIcon.more.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(
                        width: MaxTheme.Spacing.minTouchTarget,
                        height: MaxTheme.Spacing.minTouchTarget
                    )
                    .contentShape(Rectangle())
            }
            .accessibilityLabel(String(localized: "Options for \(presentation.nameText)"))
            // The glyph's own 44 pt target reaches the card's edge.
            .padding(.trailing, -12)
        }
        .padding(.vertical, 8)
        .settingsRowFrame()
        .contextMenu { actions }
    }

    @ViewBuilder
    private var actions: some View {
        Button(String(localized: "Rename…"), action: onRename)
    }
}
