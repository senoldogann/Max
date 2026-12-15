import SwiftUI

// The Mac frame tokens (`docs/mac-design.md`, "Tokens"), kept beside MaxTheme.swift
// so each file stays under 400 lines.

extension MaxTheme.Spacing {
    /// The icon rail that replaces the Mac sidebar.
    public static let railWidth: CGFloat = 84
    /// A rail glyph; the shared row icon size.
    public static let railIconSize: CGFloat = rowIconSize
    /// The selected rail icon's soft circle.
    public static let railSelectionSize: CGFloat = 44
    /// The Mac avatar in the rail, capped whatever Appearance asks for.
    public static let railAvatarSize: CGFloat = 56
    /// The centered Mac chat column: transcript and composer.
    public static let chatColumnWidth: CGFloat = 720
    /// The centered Mac content-page column.
    public static let pageColumnWidth: CGFloat = 900
    /// The Mac inspector panel.
    public static let inspectorWidth: CGFloat = 420
    /// The Mac composer's floating pill.
    public static let composerHeight: CGFloat = 64
    /// The chat list panel the "Chats" pill opens.
    public static let chatListPanelWidth: CGFloat = 340
    /// The shortest a Mac content-page list row may be (task 670,
    /// design pass 536 #12): the 28 pt Mac control size, macOS standard
    /// density. Today's rows are taller (tile, two text lines, row
    /// padding); the floor keeps a short row from collapsing under it.
    public static let macRowMinHeight: CGFloat = 28
}

extension MaxTheme.Shadow {
    /// The floating pills and panels of the Mac frame: softer than the
    /// chrome circles, because they float over the transcript.
    public static let pillOpacity: Double = 0.08
    public static let pillRadius: CGFloat = 12
    public static let pillY: CGFloat = 4
    /// A modal card over its scrim.
    public static let modalOpacity: Double = 0.18
    public static let modalRadius: CGFloat = 32
    public static let modalY: CGFloat = 12
    /// The black dim behind modal cards and the overlay inspector.
    public static let modalScrimOpacity: Double = 0.32
}

extension MaxTheme.TextStyle {
    /// Extra line spacing over the font's own leading. `macChatBody` is
    /// 16 pt at 1.45 line height (`docs/mac-design.md`, "Chat"): a 23.2 pt
    /// line, where SF Pro's own leading at 16 pt is about 19.8 pt, so the
    /// spacing that lands on 1.45 is 3.4 pt. Every other style keeps the
    /// chat's 1 pt (1.3x at the body size).
    public var lineSpacing: CGFloat {
        self == .macChatBody ? 3.4 : 1
    }
}

extension MaxTheme.Radius {
    /// Mac chat bubbles; iOS keeps `bubble`.
    public static let bubbleMac: CGFloat = 18
    /// Floating panels and grouped cards on the Mac; the card radius.
    public static let panel: CGFloat = card
    /// Settings and onboarding cards on the Mac.
    public static let modal: CGFloat = 28
}
