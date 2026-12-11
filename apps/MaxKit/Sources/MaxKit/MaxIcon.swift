import SwiftUI

/// The Lucide icons shipped with MaxKit, outlines plus two filled card glyphs.
///
/// The raw value is the imageset name in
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
    /// The options menu at the end of a goal row.
    case moreVertical = "ellipsis-vertical"
    case disclosure = "chevron-right"
    case back = "chevron-left"
    case squarePlus = "square-plus"
    case settings = "settings"
    case close = "x"
    /// The Mac toolbar's inspector toggle.
    case panelRight = "panel-right"

    // Chat
    /// The send state of the composer, in place of the microphone.
    case send = "arrow-up"

    // Profile segments
    case list = "list"
    case shieldCheck = "shield-check"
    case monitor = "monitor"
    case clockThree = "clock-3"
    /// Lucide renamed `fingerprint` to `fingerprint-pattern`; the design still calls it fingerprint.
    case fingerprint = "fingerprint-pattern"

    // Settings
    case plug = "plug"
    case smartphone = "smartphone"
    case wallet = "wallet"
    case keyRound = "key-round"
    case hand = "hand"
    case bell = "bell"
    case brush = "brush"
    case sun = "sun"
    case moon = "moon"
    case globe = "globe"
    case scanFace = "scan-face"
    case alarmClock = "alarm-clock"
    case lock = "lock"
    case userPlus = "user-plus"
    /// The shake-to-report switch in iOS Settings.
    case vibrate = "vibrate"
    /// The row that opens the problem report.
    case reportProblem = "message-square-warning"

    // Goal categories
    case heart = "heart"
    case users = "users"
    case dollarSign = "dollar-sign"
    case building = "building-2"
    case palette = "palette"
    case laptop = "laptop"
    case circleDot = "circle-dot"

    // Filled card glyphs. Lucide ships outlines only, so these are the
    // same Lucide paths filled; the asset name carries a "-filled" suffix.
    case heartFilled = "heart-filled"
    case chatFilled = "message-circle-filled"
    /// The connected status badge in the profile header.
    case zapFilled = "zap-filled"

    // Actions and status
    case share = "share"
    case pencil = "pencil"
    case search = "search"
    case squarePen = "square-pen"
    case fileText = "file-text"
    case maximize = "maximize-2"
    /// Collapses a sheet, as in the document viewer.
    case collapse = "chevron-down"
    case circlePlay = "circle-play"
    case zap = "zap"
    case check = "check"
    /// Asking Max for a fresh batch, such as "New ideas".
    case refresh = "refresh-cw"
    case calendar = "calendar"
    /// A finished scheduled run, in the feed; tinted by its status.
    case clock = "clock"
    /// A run that ended badly, in the activity feed.
    case alert = "circle-alert"

    /// The Lucide icon name, as published by the Lucide project.
    public var lucideName: String {
        rawValue.hasSuffix("-filled")
            ? String(rawValue.dropLast("-filled".count)) : rawValue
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
