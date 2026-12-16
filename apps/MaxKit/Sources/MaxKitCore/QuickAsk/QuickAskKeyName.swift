import Foundation

/// The keys a quick-ask shortcut may use, by Carbon's virtual key code.
///
/// Only keys with a name the owner reads are listed: a shortcut that showed
/// "Key 63" would teach nothing. The codes are Carbon's `kVK_*` values, the
/// same ones `RegisterEventHotKey` takes, and they are plain numbers here so
/// the package still builds for iOS, which has no Carbon.
public enum QuickAskKeyName {
    /// Carbon's virtual key code for Space.
    public static let spaceKeyCode: UInt32 = 49
    /// Carbon's virtual key code for Escape.
    public static let escapeKeyCode: UInt32 = 53

    private static let names: [UInt32: String] = [
        // Letters, in the ANSI layout's codes.
        0: "A", 1: "S", 2: "D", 3: "F", 4: "H", 5: "G", 6: "Z", 7: "X",
        8: "C", 9: "V", 11: "B", 12: "Q", 13: "W", 14: "E", 15: "R",
        16: "Y", 17: "T", 31: "O", 32: "U", 34: "I", 35: "P", 37: "L",
        38: "J", 40: "K", 45: "N", 46: "M",
        // Digits.
        18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5", 25: "9",
        26: "7", 28: "8", 29: "0",
        // Punctuation.
        24: "=", 27: "-", 30: "]", 33: "[", 39: "'", 41: ";", 42: "\\",
        43: ",", 44: "/", 47: ".", 50: "`",
        // Control and function keys.
        36: "Return", 48: "Tab", 51: "Delete", 53: "Escape", 96: "F5", 97: "F6",
        98: "F7", 100: "F8", 101: "F9", 103: "F11", 109: "F10",
        111: "F12", 115: "Home", 116: "Page Up", 117: "Forward Delete",
        118: "F4", 119: "End", 120: "F2", 121: "Page Down", 122: "F1",
        123: "←", 124: "→", 125: "↓", 126: "↑",
        // Space is listed last so its constant above reads as the one it is.
        49: "Space",
    ]

    /// The name the owner reads for `keyCode`, or nil when a shortcut may
    /// not use that key.
    public static func name(forKeyCode keyCode: UInt32) -> String? {
        names[keyCode]
    }

    /// Every key a shortcut may use, in code order.
    public static var supportedKeyCodes: [UInt32] {
        names.keys.sorted()
    }
}
