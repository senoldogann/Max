import SwiftUI

/// The circle floating just above the composer that brings an owner reading
/// further up back to the latest message: a 44 pt chrome circle (`surface`
/// fill, hairline `separator` border, soft shadow) with the `chevron-down`
/// glyph. The transcript decides when it shows (`chatShowsJumpToEnd`).
struct ChatJumpToEndButton: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            MaxIcon.collapse.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
                .maxRaisedSurface(Circle(), fill: .surface, border: .separator)
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(Text(localized("Scroll to the latest message", table: "Chat")))
        .accessibilityIdentifier("chat-jump-to-end")
    }
}
