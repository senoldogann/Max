import SwiftUI

/// A chevron on the shared glass circle that returns to the latest
/// message without shrinking its touch target (task 901).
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
                .maxGlassCircle()
        }
        .buttonStyle(MaxIconButtonStyle.chrome)
        .accessibilityLabel(Text(localized("Scroll to the latest message", table: "Chat")))
        .accessibilityIdentifier("chat-jump-to-end")
    }
}
