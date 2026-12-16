import SwiftUI

/// A bare glyph in the row icon column, with no tile or circle behind it.
/// Ideas can supply an emoji instead of the monochrome icon. Status is badged at
/// the glyph's bottom-trailing corner.
public struct MaxRowIcon: View {
    let icon: MaxIcon
    let ink: MaxTheme.ColorToken
    let statusDot: MaxTheme.ColorToken?
    let glyphSize: CGFloat
    let columnWidth: CGFloat
    private let emoji: String?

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
        emoji = nil
    }

    public init(idea row: IdeaRowModel, glyphSize: CGFloat = MaxTheme.Spacing.rowIconSize) {
        icon = row.icon
        ink = row.ink
        statusDot = row.statusDot
        self.glyphSize = glyphSize
        columnWidth = MaxTheme.Spacing.rowIconColumn
        emoji = row.emoji
    }

    public var body: some View {
        glyph
            .frame(width: glyphSize, height: glyphSize)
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

    @ViewBuilder
    private var glyph: some View {
        if let emoji {
            Text(verbatim: emoji)
                .font(.system(size: glyphSize))
                .lineLimit(1)
                .minimumScaleFactor(0.7)
        } else {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .foregroundStyle(ink.color)
        }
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
