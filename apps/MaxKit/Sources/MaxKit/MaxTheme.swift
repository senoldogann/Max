import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// The Max design language from `docs/design.md`: colors, text styles, spacing and radii.
///
/// These values mirror that document. Add a token to the document first, then here.
public enum MaxTheme {

    /// A light and dark hex value for one token.
    public struct ColorPair: Sendable, Hashable {
        public let light: String
        public let dark: String

        public init(light: String, dark: String) {
            self.light = light
            self.dark = dark
        }
    }

    /// Every color token in `docs/design/color.md`.
    public enum ColorToken: String, CaseIterable, Sendable {
        case background
        case surface
        case surfaceMuted
        /// Card, question and mail surfaces inside a reply: a step
        /// darker than `surfaceMuted` in light, so their edge shows on
        /// `background`. Assistant text itself has no bubble (task 682).
        case assistantBubble
        case textPrimary
        case textSecondary
        case textTertiary
        case userBubble
        case separator
        case controlStroke
        case link
        case statusGreen
        case statusBlue
        /// The amber status dot: darkened in light mode so the dot clears
        /// 3:1 on `background` and `surface`; the badge yellow in dark mode.
        case statusAmber
        case badgeYellow
        /// The glyph on a `badgeYellow` badge: dark in both appearances,
        /// because the badge color does not change with them.
        case onBadge
        case destructive
        /// White text and glyphs on the Identity, Soul and Memory image cards, in both appearances.
        case cardText
        /// The page behind grouped settings cards: the settings sheet and its pages.
        case groupedBackground
        /// A grouped settings card, lighter than its page in dark mode too.
        case groupedSurface
        /// A divider inside a grouped settings card, visible on `groupedSurface`.
        case groupedSeparator
        /// Destructive text, such as an unpair row's label: `destructive` darkened in light
        /// mode and lightened in dark mode so the words read at 4.5:1.
        case destructiveText
        /// The Identity card's slate gradient, light to dark corner. Content colors, equal in both
        /// appearances; white `cardText` clears 4.5:1 on all three stops.
        case identityCardStart
        case identityCardMiddle
        case identityCardEnd
        /// The Soul card's dusty-rose gradient, with the same contrast rule as the Identity stops.
        case soulCardStart
        case soulCardMiddle
        case soulCardEnd
        /// The Memory card's olive gradient, with the same contrast rule as the Soul stops.
        case memoryCardStart
        case memoryCardMiddle
        case memoryCardEnd
        /// The light and dark specks of a card's grain, drawn at 8% over its gradient.
        case cardGrainLight
        case cardGrainDark

        public var pair: ColorPair {
            switch self {
            case .background: return ColorPair(light: "#FAFAFA", dark: "#000000")
            case .surface: return ColorPair(light: "#FFFFFF", dark: "#1C1C1E")
            case .surfaceMuted: return ColorPair(light: "#F2F2F3", dark: "#2C2C2E")
            case .assistantBubble: return ColorPair(light: "#EBEBED", dark: "#1F1F1F")
            case .textPrimary: return ColorPair(light: "#111111", dark: "#F5F5F5")
            case .textSecondary: return ColorPair(light: "#6B6B70", dark: "#9A9AA0")
            case .textTertiary: return ColorPair(light: "#A1A1A6", dark: "#6B6B70")
            case .userBubble: return ColorPair(light: "#111111", dark: "#F5F5F5")
            case .separator: return ColorPair(light: "#E6E6E8", dark: "#2C2C2E")
            case .controlStroke: return ColorPair(light: "#C7C7CC", dark: "#48484A")
            case .link: return ColorPair(light: "#2F6FDE", dark: "#5A93F0")
            case .statusGreen: return ColorPair(light: "#2E7D46", dark: "#34A853")
            case .statusBlue: return ColorPair(light: "#2F6FDE", dark: "#2F6FDE")
            case .statusAmber: return ColorPair(light: "#B45309", dark: "#E3B341")
            case .badgeYellow: return ColorPair(light: "#E3B341", dark: "#E3B341")
            case .onBadge: return ColorPair(light: "#111111", dark: "#111111")
            case .destructive: return ColorPair(light: "#E5484D", dark: "#E5484D")
            case .cardText: return ColorPair(light: "#FFFFFF", dark: "#FFFFFF")
            case .groupedBackground: return ColorPair(light: "#F2F2F3", dark: "#1C1C1E")
            case .groupedSurface: return ColorPair(light: "#FFFFFF", dark: "#2C2C2E")
            case .groupedSeparator: return ColorPair(light: "#E6E6E8", dark: "#3A3A3C")
            case .destructiveText: return ColorPair(light: "#C8333A", dark: "#FF6369")
            case .identityCardStart: return ColorPair(light: "#38465A", dark: "#38465A")
            case .identityCardMiddle: return ColorPair(light: "#47586B", dark: "#47586B")
            case .identityCardEnd: return ColorPair(light: "#56687C", dark: "#56687C")
            case .soulCardStart: return ColorPair(light: "#5E4650", dark: "#5E4650")
            case .soulCardMiddle: return ColorPair(light: "#7D5A66", dark: "#7D5A66")
            case .soulCardEnd: return ColorPair(light: "#8C6B7A", dark: "#8C6B7A")
            case .memoryCardStart: return ColorPair(light: "#3F4626", dark: "#3F4626")
            case .memoryCardMiddle: return ColorPair(light: "#56602F", dark: "#56602F")
            case .memoryCardEnd: return ColorPair(light: "#6E7838", dark: "#6E7838")
            case .cardGrainLight: return ColorPair(light: "#FFFFFF", dark: "#FFFFFF")
            case .cardGrainDark: return ColorPair(light: "#000000", dark: "#000000")
            }
        }

        /// The token as a color that follows the current appearance.
        public var color: Color {
            Color(pair: pair)
        }

        /// The color used on top of this token: inverted bubbles and cards read on it.
        public var contrastingColor: Color {
            switch self {
            case .userBubble: return MaxTheme.ColorToken.background.color
            default: return MaxTheme.ColorToken.textPrimary.color
            }
        }
    }

    /// Every text style in the type-scale table of `docs/design/type.md`.
    public enum TextStyle: String, CaseIterable, Sendable {
        case screenTitle
        case profileName
        case profileHeaderName
        case sheetTitle
        case rowTitle
        case body
        case rowSubtitle
        case caption
        case sectionHeader
        case cardTitle
        case cardMeta
        case code
        case namePill
        /// A Mac content page's large title (`docs/mac-design.md`).
        case macPageTitle
        /// The Mac chat text size (`docs/mac-design.md`).
        case macChatBody

        public var font: Font {
            switch self {
            case .screenTitle:
                // The Mac's `.title` is 22 pt, which reads as a heading rather
                // than a page title in a wide window; its large title is 26 pt.
                #if os(macOS)
                    return .system(.largeTitle, design: .default, weight: .bold)
                #else
                    return .system(.title, design: .default, weight: .semibold)
                #endif
            case .profileName: return .system(.title2, design: .default, weight: .semibold)
            case .profileHeaderName: return .system(.title3, design: .default, weight: .semibold)
            case .sheetTitle: return .system(.headline, design: .default, weight: .semibold)
            case .rowTitle: return .system(.headline, design: .default, weight: .semibold)
            case .body: return .system(.body, design: .default, weight: .regular)
            case .rowSubtitle: return .system(.subheadline, design: .default, weight: .regular)
            case .caption: return .system(.footnote, design: .default, weight: .regular)
            case .sectionHeader: return .system(.footnote, design: .default, weight: .medium)
            case .cardTitle: return .system(.title2, design: .default, weight: .bold)
            case .cardMeta: return .system(.caption, design: .monospaced, weight: .regular)
            case .code: return .system(.subheadline, design: .monospaced, weight: .regular)
            case .namePill: return .system(.subheadline, design: .default, weight: .semibold)
            // The two Mac styles are fixed sizes at the default Dynamic
            // Type size; use sites scale them with `@ScaledMetric`
            // through `font(atScaledSize:)` (`MaxTheme+MacFrame.swift`).
            case .macPageTitle: return .system(size: 34, weight: .bold, design: .default)
            case .macChatBody: return .system(size: 16, weight: .regular, design: .default)
            }
        }

        public var colorToken: ColorToken {
            switch self {
            case .rowSubtitle, .caption, .sectionHeader: return .textSecondary
            case .cardTitle, .cardMeta: return .cardText
            default: return .textPrimary
            }
        }

        /// Extra letter spacing in points, or nil for the system default.
        public var tracking: CGFloat? {
            switch self {
            case .sectionHeader: return 0.5
            case .cardMeta: return 1.5
            default: return nil
            }
        }

        public var isUppercase: Bool {
            switch self {
            case .sectionHeader, .cardTitle, .cardMeta: return true
            default: return false
            }
        }
    }

    public enum Spacing {
        public static let screenMargin: CGFloat = 16
        public static let listRowVertical: CGFloat = 14
        public static let sectionGap: CGFloat = 32
        public static let avatarSize: CGFloat = 80
        /// How far the name pill tucks under the avatar's square: below the elf's feet
        /// (`AvatarFraming`), so the pill never covers the elf.
        public static let namePillOverlap: CGFloat = 4
        public static let rowIconColumn: CGFloat = 40
        public static let rowIconSize: CGFloat = 24
        /// A glyph beside caption text, as on a chat card (task 668).
        public static let captionIconSize: CGFloat = 14
        /// The Mac's inline glyph: pills, settings and setup rows, hover
        /// actions (task 668).
        public static let smallIconSize: CGFloat = 16
        /// A glyph in a Mac tile or inspector segment (task 668).
        public static let tileIconSize: CGFloat = 18
        /// The Mac card row's hover arrows (task 668).
        public static let cardArrowIconSize: CGFloat = 20
        /// The circle in the top corners of every main screen, at the touch target size.
        public static let chromeButtonSize: CGFloat = 44
        /// A destination row in the drawer.
        public static let drawerRowHeight: CGFloat = 40
        /// The drawer's icon column, so every label starts at the same inset.
        public static let drawerIconColumn: CGFloat = 32
        /// The gap between a drawer row's icon and its label.
        public static let drawerRowSpacing: CGFloat = 8
        /// The gap between the drawer's sections.
        public static let drawerSectionGap: CGFloat = 24
        /// A row in the grouped cards of settings.
        public static let settingsRowHeight: CGFloat = 52
        /// The gap between a settings row's icon and its label.
        public static let settingsRowSpacing: CGFloat = 12
        /// The gap between the grouped cards of a settings page.
        public static let settingsSectionGap: CGFloat = 24
        public static let leadingAvatarSize: CGFloat = 56
        public static let sectionDotSize: CGFloat = 10
        /// The small status dot badged on a bare row icon.
        public static let statusDotSize: CGFloat = 8
        /// The smallest allowed touch target.
        public static let minTouchTarget: CGFloat = 44
        /// The gap between the status bar and the main chrome.
        public static let chromeTopPadding: CGFloat = 4
        /// The gap between the name pill and the top of the scrolling content.
        public static let chromeBottomPadding: CGFloat = 8

    }

    /// The soft drop shadows of the chrome, the sheet circles and the drawer.
    public enum Shadow {
        public static let circleOpacity: Double = 0.08
        public static let circleRadius: CGFloat = 8
        public static let circleY: CGFloat = 2
        public static let drawerOpacity: Double = 0.12
        public static let drawerRadius: CGFloat = 16
        public static let drawerX: CGFloat = 6
        /// The black dim over the live screen while the drawer is open, per appearance: dark
        /// mode needs more, or the dim is lost on the black chat (`DrawerLayout.scrimOpacity`).
        public static let scrimOpacityLight: Double = 0.16
        public static let scrimOpacityDark: Double = 0.5
        /// The black circle behind a control on a live picture (the expand and close controls),
        /// the same in both appearances because the picture, not the page, sits behind it.
        public static let pictureControlOpacity: Double = 0.45
        /// The black dim under the full-screen viewer's top and bottom bars, in both appearances.
        public static let pictureBarScrimOpacity: Double = 0.6
    }

    public enum Radius {
        /// The fill behind a hovered Mac row (task 668).
        public static let rowHover: CGFloat = 12
        public static let bubble: CGFloat = 22
        public static let card: CGFloat = 24
        public static let compactCard: CGFloat = 20
        public static let sheet: CGFloat = 32
        public static let imageCard: CGFloat = 24
    }

    /// Text from a localized resource, in one style, with its color, case and tracking applied.
    ///
    /// The resource carries its bundle: MaxKit call sites build it with `localized(_:)`,
    /// so MaxKit strings resolve from the MaxKit catalog, while app targets pass
    /// literals that resolve from the app catalog.
    public static func text(_ resource: LocalizedStringResource, style: TextStyle) -> Text {
        text(resource, style: style, color: style.colorToken)
    }

    /// Text from a localized resource drawn in another color token, such as a label on a
    /// filled capsule.
    ///
    /// A `foregroundStyle` applied to the result of `text(_:style:)` does not win over the style's own
    /// color, so callers that need a different color pass it here.
    public static func text(
        _ resource: LocalizedStringResource, style: TextStyle, color: ColorToken,
        scaledSize: CGFloat? = nil
    ) -> Text {
        text(resource, style: style, colorPair: color.pair, scaledSize: scaledSize)
    }

    /// Text in an appearance pair, such as the on-accent label of a filled
    /// pill, whose color follows the owner's chat theme, not a fixed token.
    public static func text(
        _ resource: LocalizedStringResource, style: TextStyle, colorPair: ColorPair,
        scaledSize: CGFloat? = nil
    ) -> Text {
        // Uppercase styles need the resolved string first, uppercased with the resource's
        // locale so Turkish keeps its dotted İ; other styles keep the resource so the text
        // follows the locale while the view is alive.
        let content = style.isUppercase
            ? Text(verbatim: String(localized: resource).uppercased(with: resource.locale))
            : Text(resource)
        return styled(
            content, style: style, color: Color(pair: colorPair),
            font: scaledSize.map { style.font(atScaledSize: $0) } ?? style.font
        )
    }

    /// Text shown exactly as it arrived, in one style: message bodies, goal titles,
    /// engine errors and other dynamic text that must never go through a catalog.
    public static func verbatim(_ string: String, style: TextStyle) -> Text {
        verbatim(string, style: style, color: style.colorToken)
    }

    /// Verbatim text drawn in another color token.
    public static func verbatim(_ string: String, style: TextStyle, color: ColorToken) -> Text {
        styled(
            Text(verbatim: style.isUppercase ? string.uppercased(with: .current) : string),
            style: style,
            color: color.color
        )
    }

    /// The string the verbatim path renders, unchanged: a dynamic text is never looked up.
    public static func verbatimString(_ string: String) -> String {
        string
    }

    private static func styled(
        _ content: Text, style: TextStyle, color: Color, font: Font? = nil
    ) -> Text {
        let styled = content
            .font(font ?? style.font)
            .foregroundStyle(color)
        guard let tracking = style.tracking else { return styled }
        return styled.tracking(tracking)
    }

    /// One chat theme swatch from `docs/design/themes.md`, "Chat themes": the owner's bubble,
    /// the text on it, the accent (send button, links, selection) and the glyph on the
    /// accent. `.ink` is the original look, so it is the default.
    ///
    /// Every pair is contrast-checked by the tests: bubble text, accent on the screen
    /// background and the accent glyph all clear 4.5:1 in both appearances. That is why
    /// the dark accent is a lighter shade than the dark bubble, with a dark glyph on it.
    public enum ChatSwatch: String, CaseIterable, Codable, Sendable {
        case ink
        case blue
        case violet
        case teal
        case green
        case rose
        case amber

        /// The owner's chat bubble. Ink is soft (task 682): a pale
        /// grey pill, not the solid black one the owner called ugly.
        public var bubble: ColorPair {
            switch self {
            case .ink: return ColorPair(light: "#EFEFF1", dark: "#2C2C2E")
            case .blue: return ColorPair(light: "#1D5FD6", dark: "#2F6FDE")
            case .violet: return ColorPair(light: "#6D28D9", dark: "#7C3AED")
            case .teal: return ColorPair(light: "#0F766E", dark: "#128277")
            case .green: return ColorPair(light: "#15803D", dark: "#15803D")
            case .rose: return ColorPair(light: "#BE123C", dark: "#E11D48")
            case .amber: return ColorPair(light: "#B45309", dark: "#B45309")
            }
        }

        /// Text on the owner's bubble.
        public var onBubble: ColorPair {
            switch self {
            case .ink: return ColorToken.textPrimary.pair
            default: return ColorPair(light: "#FFFFFF", dark: "#FFFFFF")
            }
        }

        /// The accent: send button, links and selection.
        public var accent: ColorPair {
            switch self {
            case .ink: return ColorToken.textPrimary.pair
            case .blue: return ColorPair(light: "#1D5FD6", dark: "#7FB0F5")
            case .violet: return ColorPair(light: "#6D28D9", dark: "#B79CFA")
            case .teal: return ColorPair(light: "#0F766E", dark: "#5EEAD4")
            case .green: return ColorPair(light: "#15803D", dark: "#86EFAC")
            case .rose: return ColorPair(light: "#BE123C", dark: "#FDA4AF")
            case .amber: return ColorPair(light: "#B45309", dark: "#FCD34D")
            }
        }

        /// The glyph drawn on the accent, such as the composer's send arrow.
        public var onAccent: ColorPair {
            switch self {
            case .ink: return ColorToken.background.pair
            default: return ColorPair(light: "#FFFFFF", dark: "#111111")
            }
        }

        /// The swatch name shown in Appearance settings.
        public var title: String {
            switch self {
            case .ink: return String(localized: "Ink", table: "Shared", bundle: .module)
            case .blue: return String(localized: "Blue", table: "Shared", bundle: .module)
            case .violet: return String(localized: "Violet", table: "Shared", bundle: .module)
            case .teal: return String(localized: "Teal", table: "Shared", bundle: .module)
            case .green: return String(localized: "Green", table: "Shared", bundle: .module)
            case .rose: return String(localized: "Rose", table: "Shared", bundle: .module)
            case .amber: return String(localized: "Amber", table: "Shared", bundle: .module)
            }
        }
    }
}

/// The tint for a destructive button on macOS.
///
/// `role: .destructive` does not tint a bordered button on the Mac, so a view that must look
/// destructive passes this token to `.tint`. It is the design's `destructive` token, never a raw color.
public let destructiveButtonTint = MaxTheme.ColorToken.destructive
