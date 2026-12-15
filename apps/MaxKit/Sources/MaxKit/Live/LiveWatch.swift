import Foundation
import SwiftUI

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

/// What the live picture under the inspector's status line really is right
/// now, so the line never says "Live" over a stream that is down.
public enum LivePictureState: Equatable, Sendable {
    /// Frames are arriving.
    case live
    /// Asked for, no frame yet.
    case connecting
    /// The socket dropped and the client is retrying; the last frame
    /// is stale and must not read as live.
    case reconnecting
    /// The engine reports no page (the browser only).
    case idle
    /// The stream closed without an error; the last frame is stale.
    case ended
    /// The stream failed with an error.
    case failed
}

/// The browser picture's state, from the model's stream state and error.
public func browserPictureState(display: LiveBrowserDisplayState, failed: Bool) -> LivePictureState {
    if failed { return .failed }
    switch display {
    case .live: return .live
    case .waiting: return .connecting
    case .reconnecting: return .reconnecting
    case .idle: return .idle
    case .ended: return .ended
    }
}

/// The desktop picture's state. A stream that is not connected while a
/// view still owns it has ended; with no owner yet it is about to start.
/// A reconnecting stream still holds its last frame, but that frame is
/// stale, so it never reads as live.
public func desktopPictureState(
    failed: Bool, isReconnecting: Bool, isStreaming: Bool, hasFrame: Bool, viewerCount: Int
) -> LivePictureState {
    if failed { return .failed }
    // Not streaming wins over reconnecting: the model does not clear
    // its reconnecting flag on a clean close, and a dead stream must
    // not read as reconnecting forever. A real reconnect keeps the
    // stream task alive, so it still lands below.
    if !isStreaming { return viewerCount > 0 ? .ended : .connecting }
    if isReconnecting { return .reconnecting }
    return hasFrame ? .live : .connecting
}

/// A non-live state in words, from the strings the live views already use.
public func livePictureStateText(_ state: LivePictureState, choice: LiveStreamChoice) -> String {
    switch state {
    case .live:
        return String(localized: "Live", table: "Live", bundle: .module)
    case .connecting:
        return choice == .browser
            ? String(localized: "Waiting for the browser…", table: "Live", bundle: .module)
            : String(localized: "Waiting for the Mac desktop…", table: "Live", bundle: .module)
    case .reconnecting:
        return String(localized: "Reconnecting…", table: "Live", bundle: .module)
    case .idle:
        return String(localized: "Max is not using the browser right now", table: "Live", bundle: .module)
    case .ended:
        return String(localized: "The live view ended.", table: "Live", bundle: .module)
    case .failed:
        return String(localized: "The live view stopped.", table: "Live", bundle: .module)
    }
}

/// How many taps open the viewer from a live picture. One on its own,
/// but two where the caller owns the expand path (the Mac inspector's
/// viewer window), matching `docs/mac-design.md`: a double click on the
/// picture or "Expand" opens the viewer, and one click selects nothing.
public func liveExpandTapCount(callerExpands: Bool) -> Int {
    callerExpands ? 2 : 1
}

/// The inspector's status line under the live picture, from its parts:
/// "Live · HD · example.com" while Max drives, or the owner's-control words
/// alone while they hold the run. HD is named only when the frame really is
/// at least 1280 pt wide; a part that is missing leaves no stray separator.
/// While the picture is not live the line is that state's words alone
/// (`stateText`), never "Live" over a stale or missing frame.
public func liveStatusLine(
    state: LivePictureState, live: String, stateText: String,
    frameWidth: Int?, site: String?, youHaveControl: String?
) -> String {
    guard state == .live else { return stateText }
    if let youHaveControl { return youHaveControl }
    var parts = [live]
    if let frameWidth, frameWidth >= 1280 { parts.append("HD") }
    if let site, !site.isEmpty { parts.append(site) }
    return parts.joined(separator: " · ")
}
