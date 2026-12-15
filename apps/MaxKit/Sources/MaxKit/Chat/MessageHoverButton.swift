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
        .buttonStyle(.plain)
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

/// One hover button's drawing: a small `surface` circle with the
/// hairline and the floating pills' shadow, so it reads over the
/// transcript and over a bubble it overlaps on a narrow window.
struct MessageHoverButtonLabel: View {
    let icon: MaxIcon

    var body: some View {
        icon.view(size: 16)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: 28, height: 28)
            .maxRaisedSurface(
                Circle(), fill: .surface, border: .separator,
                shadowOpacity: MaxTheme.Shadow.pillOpacity,
                shadowRadius: MaxTheme.Shadow.pillRadius,
                shadowY: MaxTheme.Shadow.pillY
            )
            .contentShape(Circle())
    }
}
