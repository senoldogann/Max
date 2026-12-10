import SwiftUI

/// The Lucide outline icons shipped with MaxKit.
///
/// The raw value is the Lucide icon name and also the imageset name in
/// `Resources/Media.xcassets`. Every imageset is a template image, so the icon takes
/// the color of the surrounding foreground style. Icons are added here together with
/// the screen that uses them; `docs/design.md` lists the full plan.
public enum MaxIcon: String, CaseIterable, Sendable {
    // Tab bar
    case chat = "message-circle"
    case feed = "newspaper"
    case ideas = "lightbulb"
    case goals = "square-check"
    case library = "shapes"

    // Chrome
    case menu = "menu"
    case plus = "plus"
    case microphone = "mic"
    case more = "ellipsis"
    case disclosure = "chevron-right"
    case settings = "settings"
    case close = "x"

    // Chat
    /// The send state of the composer, in place of the microphone.
    case send = "arrow-up"

    /// The Lucide icon name, as published by the Lucide project.
    public var lucideName: String {
        rawValue
    }

    /// The imageset name in the Media asset catalog.
    public var assetName: String {
        rawValue
    }

    /// The size icons render at, in points.
    public static let renderedSize: CGFloat = 24

    /// The stroke width of the shipped SVGs, in points at the 24 pt size.
    public static let strokeWidth: CGFloat = 1.75

    /// The icon as a template image that follows the surrounding foreground style.
    public var image: Image {
        Image(assetName, bundle: .module)
    }
}
