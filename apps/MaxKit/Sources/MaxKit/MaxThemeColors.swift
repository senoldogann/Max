import Synchronization
import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

extension Color {
    /// A dynamic color from a light and dark pair.
    ///
    /// Each pair resolves to one shared color, so the same token compares
    /// equal on every read: a view that takes a color as input stays equal
    /// to its last value, and SwiftUI can skip its body.
    /// One sRGB hex color, the same in both appearances: a custom
    /// bubble color the owner picked (task 906).
    public init(hex: String) {
        let rgb = MaxHex.components(hex)
        self.init(.sRGB, red: rgb.red, green: rgb.green, blue: rgb.blue)
    }

    /// This color as canonical `#RRGGBB` in sRGB, for storing a pick
    /// from the system color picker. Alpha is dropped: a bubble is
    /// opaque, and the picker is shown without an opacity slider.
    public var srgbHex: String {
        #if os(macOS)
        let color = NSColor(self).usingColorSpace(.sRGB) ?? NSColor(self)
        return MaxHex.string(
            red: Double(color.redComponent),
            green: Double(color.greenComponent),
            blue: Double(color.blueComponent)
        )
        #else
        var red: CGFloat = 0
        var green: CGFloat = 0
        var blue: CGFloat = 0
        UIColor(self).getRed(&red, green: &green, blue: &blue, alpha: nil)
        return MaxHex.string(red: Double(red), green: Double(green), blue: Double(blue))
        #endif
    }

    public init(pair: MaxTheme.ColorPair) {
        self = themeColorCache.withLock { colors in
            if let color = colors[pair] { return color }
            let color = dynamicColor(pair)
            colors[pair] = color
            return color
        }
    }
}

/// The resolved color of every pair read so far. The design tokens and the
/// appearance themes make a small, fixed set of pairs, so it never needs
/// evicting.
private let themeColorCache = Mutex<[MaxTheme.ColorPair: Color]>([:])

private func dynamicColor(_ pair: MaxTheme.ColorPair) -> Color {
    #if os(macOS)
    Color(nsColor: NSColor(name: nil) { appearance in
        let isDark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        return NSColor(hex: isDark ? pair.dark : pair.light)
    })
    #else
    Color(uiColor: UIColor { traits in
        UIColor(hex: traits.userInterfaceStyle == .dark ? pair.dark : pair.light)
    })
    #endif
}

#if os(macOS)
extension NSColor {
    convenience init(hex: String) {
        let rgb = MaxHex.components(hex)
        self.init(srgbRed: rgb.red, green: rgb.green, blue: rgb.blue, alpha: 1)
    }
}
#else
extension UIColor {
    convenience init(hex: String) {
        let rgb = MaxHex.components(hex)
        self.init(red: rgb.red, green: rgb.green, blue: rgb.blue, alpha: 1)
    }
}
#endif
