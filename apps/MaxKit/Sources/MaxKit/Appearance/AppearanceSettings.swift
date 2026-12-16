import Foundation
import SwiftUI

/// The size of the avatar in the chat header, from Appearance settings.
///
/// `.medium` is the original 80 pt header avatar from `docs/design/themes.md`.
public enum AvatarSizeChoice: String, CaseIterable, Codable, Sendable {
    case small
    case medium
    case large
    case extraLarge

    /// The header avatar's diameter in points.
    public var diameter: CGFloat {
        switch self {
        case .small: return 56
        case .medium: return MaxTheme.Spacing.avatarSize
        case .large: return 96
        case .extraLarge: return 112
        }
    }

    /// The row label for this size.
    public var title: String {
        switch self {
        case .small: return String(localized: "Small", table: "Appearance", bundle: .module)
        case .medium: return String(localized: "Medium", table: "Appearance", bundle: .module)
        case .large: return String(localized: "Large", table: "Appearance", bundle: .module)
        case .extraLarge: return String(localized: "Extra large", table: "Appearance", bundle: .module)
        }
    }
}

/// The disc behind the header avatar's mascot.
///
/// `.system` is the original look: the transparent mascot alone, with
/// nothing behind it. A swatch paints a disc in that chat theme's bubble
/// color behind the transparent mascot, which sits smaller inside it so
/// the color shows around the elf.
public enum AvatarBackgroundChoice: Equatable, Hashable, Sendable {
    case system
    case swatch(MaxTheme.ChatSwatch)

    /// The stored value: "system", or the swatch's raw value.
    public var rawValue: String {
        switch self {
        case .system: return "system"
        case .swatch(let swatch): return swatch.rawValue
        }
    }

    public init?(rawValue: String) {
        if rawValue == "system" {
            self = .system
        } else if let swatch = MaxTheme.ChatSwatch(rawValue: rawValue) {
            self = .swatch(swatch)
        } else {
            return nil
        }
    }

    /// System first, then every swatch, in the order settings shows them.
    public static var allCases: [AvatarBackgroundChoice] {
        [.system] + MaxTheme.ChatSwatch.allCases.map { .swatch($0) }
    }

    /// The row and swatch label for this choice.
    public var title: String {
        switch self {
        case .system: return String(localized: "System", table: "Appearance", bundle: .module)
        case .swatch(let swatch): return swatch.title
        }
    }
}

extension AvatarBackgroundChoice: Codable {
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        guard let choice = AvatarBackgroundChoice(rawValue: raw) else {
            throw DecodingError.dataCorrupted(
                DecodingError.Context(
                    codingPath: decoder.codingPath,
                    debugDescription: "Unknown avatar background: \(raw)"
                )
            )
        }
        self = choice
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

/// Which messages draw a bubble behind their text (task 805).
///
/// `.onlyMine` is the original look: the owner's messages sit in the
/// chat theme's bubble and the assistant's are plain text. `.all` gives
/// the assistant's text a bubble too; `.none` drops the owner's, leaving
/// plain right-aligned text. Rich cards are never part of either
/// bubble: they draw as their own block under the text in every style.
public enum MessageBubbleStyle: String, CaseIterable, Codable, Sendable {
    case onlyMine
    case all
    case none

    /// Whether a message from this side draws a bubble behind its text.
    public func drawsBubble(isOwner: Bool) -> Bool {
        switch self {
        case .onlyMine: return isOwner
        case .all: return true
        case .none: return false
        }
    }

    /// The segment label for this style.
    public var title: String {
        switch self {
        case .onlyMine:
            return String(localized: "Mine only", table: "Appearance", bundle: .module)
        case .all:
            return String(localized: "All", table: "Appearance", bundle: .module)
        case .none:
            return String(localized: "None", table: "Appearance", bundle: .module)
        }
    }
}

/// Everything Appearance settings can change on this device.
///
/// One pure value, persisted as JSON by `AppearanceSettingsStore`. The
/// defaults are the original look: system mode, the ink swatch, only the
/// owner's messages in bubbles, the 80 pt avatar and no disc behind it.
/// Decoding tolerates missing or unknown fields, so a value written by a
/// newer build still loads with defaults for the parts this build does
/// not know, and a value written before a field existed decodes with
/// that field's default.
public struct AppearanceSettings: Codable, Equatable, Sendable {
    public var mode: AppearanceChoice
    public var chatTheme: MaxTheme.ChatSwatch
    /// A bubble color the owner picked himself (task 906), as canonical
    /// `#RRGGBB`, or nil while a preset swatch drives the bubble. The
    /// preset stays the accent's source either way; picking a preset
    /// clears this, so the swatches remain quick choices.
    public var customBubbleColor: String?
    public var messageBubbles: MessageBubbleStyle
    public var avatarSize: AvatarSizeChoice
    public var avatarBackground: AvatarBackgroundChoice

    public init(
        mode: AppearanceChoice = .system,
        chatTheme: MaxTheme.ChatSwatch = .ink,
        customBubbleColor: String? = nil,
        messageBubbles: MessageBubbleStyle = .onlyMine,
        avatarSize: AvatarSizeChoice = .medium,
        avatarBackground: AvatarBackgroundChoice = .system
    ) {
        self.mode = mode
        self.chatTheme = chatTheme
        self.customBubbleColor = customBubbleColor.flatMap(MaxHex.normalized)
        self.messageBubbles = messageBubbles
        self.avatarSize = avatarSize
        self.avatarBackground = avatarBackground
    }

    private enum CodingKeys: String, CodingKey {
        case mode, chatTheme, customBubbleColor, messageBubbles, avatarSize, avatarBackground
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        mode = Self.value(.mode, in: container, default: .system)
        chatTheme = Self.value(.chatTheme, in: container, default: .ink)
        customBubbleColor = Self.value(.customBubbleColor, in: container, default: String?.none)
            .flatMap(MaxHex.normalized)
        messageBubbles = Self.value(.messageBubbles, in: container, default: .onlyMine)
        avatarSize = Self.value(.avatarSize, in: container, default: .medium)
        avatarBackground = Self.value(.avatarBackground, in: container, default: .system)
    }

    /// One field, or its default when the stored value is missing or unknown.
    private static func value<T: Decodable>(
        _ key: CodingKeys,
        in container: KeyedDecodingContainer<CodingKeys>,
        default fallback: T
    ) -> T {
        (try? container.decodeIfPresent(T.self, forKey: key)) ?? nil ?? fallback
    }
}

/// The design tokens one `AppearanceSettings` value resolves to.
///
/// Pure mapping, covered by the tests: the chat, the header, the composer
/// and both app roots read these, so no screen hard-codes its own colors.
public struct AppearanceTokens: Equatable, Sendable {
    /// The owner's chat bubble.
    public let userBubble: MaxTheme.ColorPair
    /// Text on the owner's bubble.
    public let onUserBubble: MaxTheme.ColorPair
    /// The owner's picked bubble color, or nil for a preset: secondary
    /// text on it keeps 4.5:1 instead of the preset dimming (task 920).
    public let customBubbleColor: String?
    /// The accent: send button, links and selection.
    public let accent: MaxTheme.ColorPair
    /// The glyph drawn on the accent.
    public let onAccent: MaxTheme.ColorPair
    /// Which messages draw a bubble behind their text.
    public let messageBubbles: MessageBubbleStyle
    /// The header avatar's diameter in points.
    public let avatarDiameter: CGFloat
    /// The disc behind the header mascot, or nil for the original look.
    public let avatarBackground: MaxTheme.ColorPair?

    public init(settings: AppearanceSettings) {
        if let custom = settings.customBubbleColor {
            // One picked color in both appearances; its text follows by
            // the contrast rule, so it clears 4.5:1 on any color.
            userBubble = MaxTheme.ColorPair(light: custom, dark: custom)
            let text = MaxContrast.readableTextHex(onBubbleHex: custom)
            onUserBubble = MaxTheme.ColorPair(light: text, dark: text)
            customBubbleColor = custom
        } else {
            userBubble = settings.chatTheme.bubble
            onUserBubble = settings.chatTheme.onBubble
            customBubbleColor = nil
        }
        accent = settings.chatTheme.accent
        onAccent = settings.chatTheme.onAccent
        messageBubbles = settings.messageBubbles
        avatarDiameter = settings.avatarSize.diameter
        switch settings.avatarBackground {
        case .system: avatarBackground = nil
        case .swatch(let swatch): avatarBackground = swatch.bubble
        }
    }

    /// The tokens of the default settings: the original look.
    public static let `default` = AppearanceTokens(settings: AppearanceSettings())
}
