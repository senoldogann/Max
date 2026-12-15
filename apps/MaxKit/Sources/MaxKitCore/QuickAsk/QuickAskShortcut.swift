import Foundation

/// A key combination that opens the quick-ask panel from any app.
///
/// The value holds Carbon's virtual key code and its own copy of the modifier
/// bits, so it can be tested on any machine and the package still builds for
/// iOS. The Mac app's `GlobalHotKey` translates it for Carbon.
public struct QuickAskShortcut: Equatable, Hashable, Sendable, Codable {

    /// The modifier keys, named as the owner reads them.
    ///
    /// The bit values are Carbon's, so the Mac app can pass them on without a
    /// second table; iOS never sees them.
    public struct Modifiers: OptionSet, Hashable, Sendable, Codable {
        public let rawValue: UInt32

        public init(rawValue: UInt32) {
            self.rawValue = rawValue
        }

        public static let command = Modifiers(rawValue: 1 << 0)
        public static let shift = Modifiers(rawValue: 1 << 1)
        public static let option = Modifiers(rawValue: 1 << 2)
        public static let control = Modifiers(rawValue: 1 << 3)

        /// The bits a shortcut may carry. Every other bit is dropped on the
        /// way in, so a value built from a stray flag stays comparable.
        public static let supported: Modifiers = [.control, .option, .shift, .command]

        public var isEmpty: Bool {
            rawValue == 0
        }

        /// The modifiers as Apple writes them, in Apple's order: ⌃⌥⇧⌘.
        var displayPrefix: String {
            var prefix = ""
            if contains(.control) { prefix += "⌃" }
            if contains(.option) { prefix += "⌥" }
            if contains(.shift) { prefix += "⇧" }
            if contains(.command) { prefix += "⌘" }
            return prefix
        }
    }

    /// Carbon's virtual key code for the key that is pressed with the
    /// modifiers, such as 49 for Space.
    public let keyCode: UInt32
    /// The modifiers held with the key.
    public let modifiers: Modifiers

    /// A shortcut the system can register: a key it has a name for, and at
    /// least one of Command, Option or Control. Shift alone is ordinary
    /// typing, so it is refused, and so is no modifier at all.
    public init(keyCode: UInt32, modifiers: Modifiers) throws {
        guard QuickAskKeyName.name(forKeyCode: keyCode) != nil else {
            throw QuickAskShortcutError.unsupportedKey
        }
        let cleaned = modifiers.intersection(.supported)
        guard !cleaned.isEmpty else {
            throw QuickAskShortcutError.missingModifier
        }
        guard cleaned != .shift else {
            throw QuickAskShortcutError.shiftOnly
        }
        self.keyCode = keyCode
        self.modifiers = cleaned
    }

    private enum CodingKeys: String, CodingKey {
        case keyCode
        case modifiers
    }

    /// Decodes a stored shortcut through the same rules, so a hand-edited or
    /// half-written value can never become a shortcut the system refuses.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let keyCode = try container.decode(UInt32.self, forKey: .keyCode)
        let modifiers = try container.decode(Modifiers.self, forKey: .modifiers)
        try self.init(keyCode: keyCode, modifiers: modifiers)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(keyCode, forKey: .keyCode)
        try container.encode(modifiers, forKey: .modifiers)
    }

    /// Option-Command-Space: free in macOS and reachable with one hand.
    public static let standard: QuickAskShortcut = {
        guard
            let standard = try? QuickAskShortcut(
                keyCode: QuickAskKeyName.spaceKeyCode, modifiers: [.option, .command]
            )
        else {
            preconditionFailure("Option-Command-Space must be a valid shortcut")
        }
        return standard
    }()

    /// The key's name, such as "Space" or "A".
    public var keyName: String {
        QuickAskKeyName.name(forKeyCode: keyCode) ?? "Key \(keyCode)"
    }

    /// The shortcut as the owner reads it, such as "⌥⌘Space".
    public var display: String {
        modifiers.displayPrefix + keyName
    }
}

/// Why a key combination cannot be a global shortcut.
public enum QuickAskShortcutError: Error, Equatable, Sendable {
    /// The key has no name, so the panel could not show it.
    case unsupportedKey
    /// No modifier at all: the panel would open while the owner types.
    case missingModifier
    /// Shift alone is typing, not a shortcut.
    case shiftOnly
}
