import Foundation
import SwiftUI

extension EnvironmentValues {
    /// True while the Mac inspector shows its live panel. The in-chat live
    /// card hides then: the same picture never shows twice (decision 3319).
    @Entry public var maxLiveInspectorShown = false
}

/// Which live picture a run offers to watch: its browser page or the Mac's
/// desktop. One kind at a time, so the card, the mini player and the viewer
/// all name the same picture.
public enum LiveWatchKind: String, Equatable, Sendable {
    case browser
    case desktop
}

/// The live picture this chat's run offers, or nil when it uses neither the
/// browser nor the Mac, or has ended: the picture it used most recently,
/// which stays while the reply finishes, matching the card the transcript
/// already showed for the browser.
public func liveWatchKind(for transcript: ChatTranscript) -> LiveWatchKind? {
    guard transcript.isRunning else { return nil }
    return transcript.lastLiveKind
}

/// Whether the mini player floats over the chat: a live picture exists, its
/// in-chat card is scrolled out of view, and the full viewer is not open.
/// The same picture never shows twice (decision 3319); when the run ends
/// the kind is nil and the player hides with it.
public func showsLiveMiniPlayer(
    kind: LiveWatchKind?, cardVisible: Bool, viewerOpen: Bool
) -> Bool {
    kind != nil && !cardVisible && !viewerOpen
}

/// The mini player's fixed measures from the approved design: 184 pt wide
/// with a 16 pt radius, folding to a 44 pt "Live" pill.
public enum LiveMiniPlayerMetrics {
    public static let width: CGFloat = 184
    public static let cornerRadius: CGFloat = 16
    public static let pillHeight: CGFloat = 44
    /// The picture's height at the stream's 16:10 until a frame says more.
    public static var pictureHeight: CGFloat { width * 10 / 16 }
}

/// A point inside `bounds`, kept at least `margin` from every edge, for a
/// view of `size` whose top-left corner sits at the point. The owner drags
/// the mini player anywhere; this clamp is what keeps it in the safe area
/// and above the composer, whose top edge is the bounds' bottom.
public func clampedLiveMiniOrigin(
    _ origin: CGPoint, size: CGSize, in bounds: CGRect, margin: CGFloat = 8
) -> CGPoint {
    let maxX = max(bounds.minX + margin, bounds.maxX - margin - size.width)
    let maxY = max(bounds.minY + margin, bounds.maxY - margin - size.height)
    return CGPoint(
        x: min(max(origin.x, bounds.minX + margin), maxX),
        y: min(max(origin.y, bounds.minY + margin), maxY)
    )
}

/// Where the mini player rests before the owner ever drags it: the
/// bottom-trailing corner of `bounds`, above the composer.
public func defaultLiveMiniOrigin(size: CGSize, in bounds: CGRect, margin: CGFloat = 8) -> CGPoint {
    clampedLiveMiniOrigin(
        CGPoint(x: bounds.maxX - margin - size.width, y: bounds.maxY - margin - size.height),
        size: size, in: bounds, margin: margin
    )
}

/// The inspector's status line under the live picture, from its parts:
/// "Live · HD · example.com" while Max drives, or the owner's-control words
/// alone while they hold the run. HD is named only when the frame really is
/// at least 1280 pt wide; a part that is missing leaves no stray separator.
public func liveStatusLine(
    live: String, frameWidth: Int?, site: String?, youHaveControl: String?
) -> String {
    if let youHaveControl { return youHaveControl }
    var parts = [live]
    if let frameWidth, frameWidth >= 1280 { parts.append("HD") }
    if let site, !site.isEmpty { parts.append(site) }
    return parts.joined(separator: " · ")
}
