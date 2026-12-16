import SwiftUI

/// A plain chevron that returns to the latest message without shrinking its touch target.
struct ChatJumpToEndButton: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            MaxIcon.collapse.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
        }
        .buttonStyle(MaxIconButtonStyle.chrome)
        .accessibilityLabel(Text(localized("Scroll to the latest message", table: "Chat")))
        .accessibilityIdentifier("chat-jump-to-end")
    }
}
