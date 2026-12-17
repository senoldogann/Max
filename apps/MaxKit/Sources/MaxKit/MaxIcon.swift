import SwiftUI
#if os(macOS)
import AppKit
#endif

/// The Lucide icons shipped with MaxKit, outlines plus two filled card glyphs.
///
/// The raw value is the imageset name in
/// `Resources/Media.xcassets`. Every imageset is a template image, so the icon takes
/// the color of the surrounding foreground style. Icons are added here together with
/// the screen that uses them; `docs/design/icons.md` lists the full plan.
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
    /// A pop-up choice: the current value with this glyph after it.
    case chevronsUpDown = "chevrons-up-down"
    /// The app's main window, in the menu bar panel.
    case appWindow = "app-window"
    /// The trailing inspector of the main window: the Mac toolbar's toggle
    /// and the menu bar panel's row.
    case panelRight = "panel-right"
    /// The drawer the iPhone chrome's menu circle opens: staggered
    /// lines, the plain hamburger's shape with a lighter rhythm (owner,
    /// 2026-12-17, in place of task 901's panel glyph).
    case drawerMenu = "text-align-start"
    /// The Setup checklist in the Mac Settings sidebar.
    case listChecks = "list-checks"

    // Chat
    /// The send state of the composer, in place of the microphone.
    case send = "arrow-up"
    /// Queueing behind the running reply, in place of send (task 803).
    case queue = "list-ordered"
    /// Taking a photo to attach, in the composer's attach menu.
    case camera = "camera"
    /// Choosing a photo to attach, and an image attachment's glyph.
    case image = "image"
    /// Choosing a file to attach, and a file attachment's glyph.
    case paperclip = "paperclip"
    /// Saving a photo from the media viewer.
    case download = "download"
    /// Copying a message from its Mac hover actions.
    case copy = "copy"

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
    /// The About row in iOS and Mac Settings.
    case info = "info"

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
    /// Excel and PowerPoint files on the office file row (task 915).
    case fileSpreadsheet = "file-spreadsheet"
    case presentation = "presentation"
    case maximize = "maximize-2"
    /// Collapses a sheet, as in the document viewer, and jumps the chat
    /// down to its latest message.
    case collapse = "chevron-down"
    case circlePlay = "circle-play"
    case pin = "pin"
    /// Playing a video attachment, on its poster in the bubble.
    case play = "play"
    /// A video attachment's glyph, where it has no poster.
    case video = "video"
    case zap = "zap"
    case check = "check"
    /// Asking Max for a fresh batch, such as "New ideas".
    case refresh = "refresh-cw"
    case calendar = "calendar"
    /// A scheduled run's quiet chip in chat (task 860).
    case calendarClock = "calendar-clock"
    /// A finished scheduled run, in the feed; its status is a small dot.
    case clock = "clock"
    /// A run that ended badly, in the activity feed.
    case alert = "circle-alert"

    // Result cards, the product detail and the in-app browser (task 642)
    case arrowLeft = "arrow-left"
    case arrowRight = "arrow-right"
    /// Opening a card's page in the in-app browser.
    case externalLink = "external-link"
    case reply = "reply"
    /// "Buy with Max", and a product card with no picture (task 882).
    case shoppingBag = "shopping-bag"
    /// A place card with no picture (task 882).
    case mapPin = "map-pin"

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
    public static let strokeWidth: CGFloat = 2.25

    /// The icon as a template image that follows the surrounding foreground style.
    ///
    /// Decorative: VoiceOver skips it rather than reading the asset name
    /// ("clock-3", "ellipsis"). A control whose only content is an icon
    /// carries its own `accessibilityLabel`, or uses `image(label:)`.
    public var image: Image {
        Image(decorative: assetName, bundle: .module)
    }

    /// The icon as a template image that VoiceOver reads as `label`, for
    /// a place where the image itself is the element, such as a tab item.
    public func image(label: Text) -> Image {
        Image(assetName, bundle: .module, label: label)
    }

    /// The icon scaled to a square of `size` points. The asset's intrinsic
    /// size is 24 pt, so a plain `image` in a smaller frame overflows it;
    /// this one is resizable and fits the frame.
    public func view(size: CGFloat) -> some View {
        image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
    }

    #if os(macOS)
    /// The icon as a template `NSImage` of `size` points, for places that
    /// take an image rather than a view, such as the menu bar status item.
    /// A missing asset is a build defect the asset tests rule out.
    public func templateImage(size: CGFloat) -> NSImage {
        guard let source = Bundle.module.image(forResource: assetName),
            let image = source.copy() as? NSImage
        else { preconditionFailure("MaxIcon asset \(assetName) is missing from MaxKit") }
        image.size = NSSize(width: size, height: size)
        image.isTemplate = true
        return image
    }
    #endif
}
