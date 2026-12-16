import SwiftUI

/// A bare monochrome glyph in the row icon column, with no tile or circle
/// behind it. Status, when there is any, is only the small dot badged at
/// the glyph's bottom-trailing corner.
public struct MaxRowIcon: View {
    let icon: MaxIcon
    let ink: MaxTheme.ColorToken
    let statusDot: MaxTheme.ColorToken?
    let glyphSize: CGFloat
    let columnWidth: CGFloat

    public init(
        icon: MaxIcon, ink: MaxTheme.ColorToken = .textPrimary,
        statusDot: MaxTheme.ColorToken? = nil,
        glyphSize: CGFloat = MaxTheme.Spacing.rowIconSize,
        columnWidth: CGFloat = MaxTheme.Spacing.rowIconColumn
    ) {
        self.icon = icon
        self.ink = ink
        self.statusDot = statusDot
        self.glyphSize = glyphSize
        self.columnWidth = columnWidth
    }

    public var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: glyphSize, height: glyphSize)
            .foregroundStyle(ink.color)
            .overlay(alignment: .bottomTrailing) {
                if let statusDot {
                    Circle()
                        .fill(statusDot.color)
                        .frame(
                            width: MaxTheme.Spacing.statusDotSize,
                            height: MaxTheme.Spacing.statusDotSize
                        )
                        .offset(x: 2, y: 2)
                }
            }
            .frame(width: columnWidth, height: columnWidth)
            .accessibilityHidden(true)
    }
}

/// The bare icon shared by the action and approval cards and the approval
/// rows, in the 40 pt row column.
public struct ChatCardIcon: View {
    let icon: MaxIcon

    public init(icon: MaxIcon) {
        self.icon = icon
    }

    public var body: some View {
        MaxRowIcon(icon: icon)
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
