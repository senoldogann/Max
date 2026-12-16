import SwiftUI

/// One message action under a bubble (`MessageBubble`, task 796): a
/// plain button around `MessageHoverButtonLabel`, named for VoiceOver
/// and found by a UI test through its identifier.
struct MessageHoverButton: View {
    let icon: MaxIcon
    let label: LocalizedStringResource
    let identifier: String
    let action: () -> Void
    /// Reports keyboard focus, so the row reveals itself when tabbed to.
    var onFocusChange: (Bool) -> Void = { _ in }

    var body: some View {
        Button(action: action) {
            MessageHoverButtonLabel(icon: icon, onFocusChange: onFocusChange)
        }
        .buttonStyle(MaxIconButtonStyle.quiet)
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
    }
}

/// One action button's drawing: a plain 16 pt glyph, no plate
/// (task 794), flush with the leading edge of its target so the row's
/// first glyph lines up with the reply's text. The target is 28 pt on
/// the Mac and the 44 pt touch target on the iPhone; `MaxIconButtonStyle`
/// gives it its ink and pointer cursor.
struct MessageHoverButtonLabel: View {
    let icon: MaxIcon
    var onFocusChange: (Bool) -> Void = { _ in }

    @Environment(\.isFocused) private var isFocused

    var body: some View {
        icon.view(size: 16)
            .frame(width: target, height: target, alignment: .leading)
            .contentShape(Rectangle())
            .onChange(of: isFocused) { _, focused in onFocusChange(focused) }
    }

    private var target: CGFloat {
        #if os(iOS)
            MaxTheme.Spacing.minTouchTarget
        #else
            28
        #endif
    }
}

/// The iPhone tap reveal for the message action row (task 796):
/// simultaneous, so links, cards and the long-press menu keep their
/// own gestures and the tap only toggles the row. A no-op on the Mac,
/// where hover and keyboard focus reveal it.
struct MessageTapReveal: ViewModifier {
    let enabled: Bool
    let toggle: () -> Void

    func body(content: Content) -> some View {
        #if os(iOS)
            if enabled {
                content.simultaneousGesture(TapGesture().onEnded(toggle))
            } else {
                content
            }
        #else
            content
        #endif
    }
}
