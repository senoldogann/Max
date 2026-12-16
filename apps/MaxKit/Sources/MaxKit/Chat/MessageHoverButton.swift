import SwiftUI

/// One Mac hover button beside a bubble (`MessageBubble`): a plain
/// button around `MessageHoverButtonLabel`, named for VoiceOver and
/// found by a UI test through its identifier.
struct MessageHoverButton: View {
    let icon: MaxIcon
    let label: LocalizedStringResource
    let identifier: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            MessageHoverButtonLabel(icon: icon)
        }
        .buttonStyle(MaxIconButtonStyle.quiet)
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

/// One hover button's drawing: a plain 16 pt glyph in a 28 pt target,
/// no plate (task 794); `MaxIconButtonStyle` gives it its ink.
struct MessageHoverButtonLabel: View {
    let icon: MaxIcon

    var body: some View {
        icon.view(size: 16)
            .frame(width: 28, height: 28)
            .contentShape(Rectangle())
    }
}
