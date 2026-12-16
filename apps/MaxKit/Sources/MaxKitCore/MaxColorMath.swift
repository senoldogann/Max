import Foundation

/// Parses the `#RRGGBB` values used by the design tokens. Pure, so it runs on either platform.
public enum MaxHex {
    /// The red, green and blue components in the 0...1 range. Malformed input returns black.
    public static func components(_ hex: String) -> (red: Double, green: Double, blue: Double) {
        let digits = hex.hasPrefix("#") ? String(hex.dropFirst()) : hex
        guard digits.count == 6, let value = UInt32(digits, radix: 16) else {
            return (red: 0, green: 0, blue: 0)
        }
        return (
            red: Double((value >> 16) & 0xFF) / 255,
            green: Double((value >> 8) & 0xFF) / 255,
            blue: Double(value & 0xFF) / 255
        )
    }

    /// The canonical `#RRGGBB` form (uppercase, leading `#`), or nil when
    /// the value is not exactly six hex digits. Stored custom colors go
    /// through this, so a malformed stored value is dropped, not drawn.
    public static func normalized(_ hex: String) -> String? {
        let digits = hex.hasPrefix("#") ? String(hex.dropFirst()) : hex
        guard digits.count == 6, UInt32(digits, radix: 16) != nil else { return nil }
        return "#" + digits.uppercased()
    }

    /// The `#RRGGBB` value of sRGB channels in the 0...1 range, clamped.
    public static func string(red: Double, green: Double, blue: Double) -> String {
        func byte(_ channel: Double) -> Int {
            Int((min(max(channel, 0), 1) * 255).rounded())
        }
        return String(format: "#%02X%02X%02X", byte(red), byte(green), byte(blue))
    }
}

/// WCAG contrast between two `#RRGGBB` colors. Pure, so the tests can pin every
/// chat swatch in `docs/design/themes.md` at 4.5:1 or better.
public enum MaxContrast {
    /// The contrast ratio, from 1 (identical) to 21 (black on white).
    public static func ratio(_ first: String, _ second: String) -> Double {
        let a = relativeLuminance(first)
        let b = relativeLuminance(second)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }

    /// WCAG relative luminance of an sRGB color, channels in 0...1.
    public static func luminance(red: Double, green: Double, blue: Double) -> Double {
        0.2126 * linearized(min(max(red, 0), 1))
            + 0.7152 * linearized(min(max(green, 0), 1))
            + 0.0722 * linearized(min(max(blue, 0), 1))
    }

    /// The contrast ratio between two relative luminances.
    public static func ratio(textLuminance: Double, backgroundLuminance: Double) -> Double {
        (max(textLuminance, backgroundLuminance) + 0.05)
            / (min(textLuminance, backgroundLuminance) + 0.05)
    }

    /// The text color for a bubble of any picked color (task 906): pure
    /// white or pure black, whichever contrasts more. The better of the
    /// two always clears 4.5:1 — the worst case is the luminance where
    /// both ratios meet, about 4.58:1 — so no picked color can make the
    /// owner's words unreadable.
    public static func readableTextHex(onBubbleHex hex: String) -> String {
        ratio("#FFFFFF", hex) >= ratio("#000000", hex) ? "#FFFFFF" : "#000000"
    }

    private static func relativeLuminance(_ hex: String) -> Double {
        let rgb = MaxHex.components(hex)
        return luminance(red: rgb.red, green: rgb.green, blue: rgb.blue)
    }

    private static func linearized(_ component: Double) -> Double {
        component <= 0.03928 ? component / 12.92 : pow((component + 0.055) / 1.055, 2.4)
    }
}
