import SwiftUI

/// The one pointer and icon-button dress of `docs/design.md`, "Icon
/// buttons and the pointer" (task 794).
///
/// Every clickable area on the Mac shows the pointing hand: the shared
/// button styles apply `maxPointerCursor()`, and `.maxPlain` stands in for
/// the system `.plain` style so a plain button gets it too. Icon-only
/// chrome draws no plate behind its glyph: the icon sits in its own color
/// on whatever is under it, and hover, press and disabled change the ink.

/// The ink an icon-only button draws, from its state. Pure, so the tests
/// cover it.
public enum MaxIconInk {

    /// The glyph's color token: `hover` while the pointer is over the
    /// button or it has keyboard focus, `rest` otherwise.
    public static func token(
        rest: MaxTheme.ColorToken, hover: MaxTheme.ColorToken, isHovered: Bool
    ) -> MaxTheme.ColorToken {
        isHovered ? hover : rest
    }

    /// The glyph's opacity: dimmed while pressed, faint while disabled.
    public static func opacity(isPressed: Bool, isEnabled: Bool) -> Double {
        if !isEnabled { return 0.35 }
        return isPressed ? 0.5 : 1
    }
}

/// An icon-only button with no plate: the label (a glyph in a frame at
/// least the hit target) draws in `rest`, turns `hover` under the pointer
/// or keyboard focus, and dims while pressed or disabled. The whole frame
/// takes the click and shows the pointing hand on the Mac.
public struct MaxIconButtonStyle: ButtonStyle {
    let rest: MaxTheme.ColorToken
    let hover: MaxTheme.ColorToken

    public init(rest: MaxTheme.ColorToken, hover: MaxTheme.ColorToken) {
        self.rest = rest
        self.hover = hover
    }

    public func makeBody(configuration: Configuration) -> some View {
        MaxIconButtonBody(configuration: configuration, rest: rest, hover: hover)
    }
}

private struct MaxIconButtonBody: View {
    let configuration: ButtonStyleConfiguration
    let rest: MaxTheme.ColorToken
    let hover: MaxTheme.ColorToken
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.isFocused) private var isFocused
    @State private var isHovered = false

    var body: some View {
        configuration.label
            .foregroundStyle(
                MaxIconInk.token(rest: rest, hover: hover, isHovered: isHovered || isFocused).color
            )
            .opacity(MaxIconInk.opacity(isPressed: configuration.isPressed, isEnabled: isEnabled))
            .contentShape(Rectangle())
            .onHover { isHovered = $0 }
            .maxPointerCursor()
    }
}

/// The system `.plain` button with the Mac's pointing hand: it looks and
/// behaves exactly as `.plain` does. Use `.maxPlain` wherever a button
/// draws its own label.
public struct MaxPlainButtonStyle: PrimitiveButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        Button(configuration)
            .buttonStyle(PlainButtonStyle())
            .maxPointerCursor()
    }
}

extension PrimitiveButtonStyle where Self == MaxPlainButtonStyle {
    /// `.plain` with the pointing hand on the Mac.
    public static var maxPlain: MaxPlainButtonStyle { MaxPlainButtonStyle() }
}

extension ButtonStyle where Self == MaxIconButtonStyle {
    /// Chrome on a page (close, arrows, more, plus): the primary ink,
    /// softening to the secondary one under the pointer.
    public static var maxIconChrome: MaxIconButtonStyle {
        MaxIconButtonStyle(rest: .textPrimary, hover: .textSecondary)
    }

    /// A quiet control (the Mac's small close and hover actions, an idle
    /// rail icon): the secondary ink, brightening to the primary one.
    public static var maxIconQuiet: MaxIconButtonStyle {
        MaxIconButtonStyle(rest: .textSecondary, hover: .textPrimary)
    }
}

extension View {
    /// The pointing hand over this view on the Mac, for anything that
    /// takes a click; a no-op on iOS. The shared button styles apply it,
    /// so a view needs it by hand only for a tap gesture or a menu label.
    public func maxPointerCursor() -> some View {
        #if os(macOS)
            pointerStyle(.link)
        #else
            self
        #endif
    }
}
