import Foundation
import Observation

/// Whether a live browser or desktop view is on screen right now.
///
/// `LiveBrowserView` and `LiveDesktopView` mark themselves here when
/// they appear and unmark when they disappear, counting owners the way
/// the stream itself does, so the chat card and the full sheet over it
/// never clear each other's mark. The roots read it when a problem
/// report opens: a screenshot that would show the shared browser or
/// the Mac's desktop starts excluded, and the owner can still include
/// it in the sheet. One shared counter, like `DiagnosticsLog.shared`,
/// because the views that mark it and the root that reads it are in
/// different targets with no view between them to pass it through.
@MainActor
@Observable
public final class LiveViewVisibility {
    /// The one counter of the running app.
    public static let shared = LiveViewVisibility()

    /// How many live views are on screen.
    public private(set) var visibleCount = 0

    public init() {}

    /// A live browser or desktop view is on screen.
    public var isVisible: Bool {
        visibleCount > 0
    }

    /// One live view appeared.
    public func viewAppeared() {
        visibleCount += 1
    }

    /// One live view disappeared. An extra call with none visible
    /// leaves the count at zero instead of going negative.
    public func viewDisappeared() {
        visibleCount = max(0, visibleCount - 1)
    }
}
