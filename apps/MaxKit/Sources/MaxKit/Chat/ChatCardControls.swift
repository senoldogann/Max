import SwiftUI

/// The tile shared by the action and approval cards and the approval rows.
public struct ChatCardIcon: View {
    let icon: MaxIcon

    public init(icon: MaxIcon) {
        self.icon = icon
    }

    public var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .frame(width: MaxTheme.Spacing.rowIconColumn, height: MaxTheme.Spacing.rowIconColumn)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: RoundedRectangle(cornerRadius: 12))
            .accessibilityHidden(true)
    }
}

public struct ChatCardButton: View {
    let title: LocalizedStringResource
    let fill: MaxTheme.ColorToken
    let ink: MaxTheme.ColorToken?
    let height: CGFloat
    let action: () -> Void

    public init(
        title: LocalizedStringResource, fill: MaxTheme.ColorToken, ink: MaxTheme.ColorToken?,
        height: CGFloat = 44, action: @escaping () -> Void
    ) {
        self.title = title
        self.fill = fill
        self.ink = ink
        self.height = height
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            label
                .frame(maxWidth: .infinity, minHeight: height)
                .padding(.horizontal, 12)
                .background(fill.color, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
    }

    private var label: Text {
        if let ink {
            return MaxTheme.text(title, style: .body, color: ink)
        } else {
            // Light text is fixed on the approval accent in either appearance.
            let lightSurface = MaxTheme.ColorToken.surface.pair.light
            return Text(title).font(MaxTheme.TextStyle.body.font)
                .foregroundColor(Color(pair: .init(light: lightSurface, dark: lightSurface)))
        }
    }
}
