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
    /// The chat list panel fits its rows between these heights, so two
    /// chats do not float in the full panel (task 669).
    public static let chatListPanelMinHeight: CGFloat = 200
    public static let chatListPanelMaxHeight: CGFloat = 440
    /// The rail avatar's floor, so a small Appearance choice cannot move
    /// its dot and badge off the rail's alignment (task 669).
    public static let railAvatarMinSize: CGFloat = 44
    /// The widest the Mac status pill may grow before its text truncates
    /// in the middle, so a long line never reaches the "Chats" pill.
    public static let macStatusPillMaxWidth: CGFloat = 320
    /// The iPhone name pill's cap, stated beside the Mac one (task 669).
    public static let phoneStatusPillMaxWidth: CGFloat = 240
    /// The Mac transcript's top inset: the floating pills sit at 12 pt
    /// and stand 36 pt tall, so the first row clears them by 12 pt.
    public static let macTranscriptTopInset: CGFloat = 60
    /// The shortest a Mac content-page list row may be (task 670,
    /// design pass 536 #12): the 28 pt Mac control size, macOS standard
    /// density. Today's rows are taller (tile, two text lines, row
    /// padding); the floor keeps a short row from collapsing under it.
    public static let macRowMinHeight: CGFloat = 28
}

/// The chat list panel's height for a measured content height: the
/// content, clamped to the panel tokens (task 669).
public func chatListPanelHeight(contentHeight: CGFloat) -> CGFloat {
    min(
        max(contentHeight, MaxTheme.Spacing.chatListPanelMinHeight),
        MaxTheme.Spacing.chatListPanelMaxHeight
    )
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
    /// The size at the default Dynamic Type size, for the two Mac styles
    /// that are not a system text style: `macPageTitle` keeps its 34 pt
    /// and `macChatBody` its 16 pt (task 670, design pass 536 #12).
    /// Every other style is a system text style and scales on its own,
    /// so it has no fixed base size.
    public var baseSize: CGFloat? {
        switch self {
        case .macPageTitle: return 34
        case .macChatBody: return 16
        default: return nil
        }
    }

    /// The system text style a fixed-size style scales relative to, for
    /// `@ScaledMetric(relativeTo:)`: the page title follows `largeTitle`
    /// (34 pt at the default size on iOS, the closest style), the chat
    /// body follows `body`, like the other chat measurements. Nil for
    /// the system styles, which need no metric.
    public var scalingStyle: Font.TextStyle? {
        switch self {
        case .macPageTitle: return .largeTitle
        case .macChatBody: return .body
        default: return nil
        }
    }

    /// The style's font at a Dynamic Type-scaled size: a use site holds
    /// `@ScaledMetric(relativeTo: style.scalingStyle)` seeded with
    /// `baseSize` and passes its value here, so the Mac styles grow and
    /// shrink with Dynamic Type while staying 34/16 pt at the default
    /// size. A system style ignores the size and returns `font`, which
    /// already scales, so shared call sites can pass one metric for
    /// both platforms.
    public func font(atScaledSize size: CGFloat) -> Font {
        switch self {
        case .macPageTitle: return .system(size: size, weight: .bold, design: .default)
        case .macChatBody: return .system(size: size, weight: .regular, design: .default)
        default: return font
        }
    }

    /// Extra line spacing over the font's own leading. `macChatBody` is
    /// 16 pt at 1.45 line height (`docs/mac-design.md`, "Chat"): a 23.2 pt
    /// line, where SF Pro's own leading at 16 pt is about 19.8 pt, so the
    /// spacing that lands on 1.45 is 3.4 pt. Every other style keeps the
    /// chat's 1 pt (1.3x at the body size). The value is at the base
    /// size; a use site scales it with the same `@ScaledMetric` as the
    /// font, so the 1.45 ratio holds at other Dynamic Type sizes.
    public var lineSpacing: CGFloat {
        self == .macChatBody ? 3.4 : 1
    }
}

extension MaxTheme {
    /// Text in a style at a Dynamic Type-scaled size, for the Mac styles
    /// whose base size is fixed (`TextStyle.baseSize`): the caller holds
    /// the `@ScaledMetric` and passes its value, so the text scales with
    /// the environment while `font` alone stays at the base size.
    public static func text(
        _ resource: LocalizedStringResource, style: TextStyle, scaledSize: CGFloat
    ) -> Text {
        text(resource, style: style, color: style.colorToken, scaledSize: scaledSize)
    }
}

extension MaxTheme.Radius {
    /// Mac chat bubbles; iOS keeps `bubble`.
    public static let bubbleMac: CGFloat = 18
    /// Floating panels and grouped cards on the Mac; the card radius.
    public static let panel: CGFloat = card
    /// Settings and onboarding cards on the Mac.
    public static let modal: CGFloat = 28
    /// The composer's corners never grow past the card radius as the
    /// draft grows (task 669); one line on iOS already sits at the cap.
    public static let composerMax: CGFloat = card
    /// A question's choice rows: tighter than a card, as they ask
    /// rather than open (task 669).
    public static let questionRow: CGFloat = 12
}
