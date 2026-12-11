import Foundation

/// Where the app's connection to maxd stands, as the live view sees it.
public enum LiveConnectionPhase: Sendable, Equatable {
    /// maxd answers: the live view runs on the current client.
    case connected
    /// maxd stopped answering, the usual sign of a short engine restart:
    /// the chat keeps its session and waits for maxd to come back.
    case offline
    /// Nothing reconnecting can fix soon: a rejected token, an update
    /// needed, an unpaired device or a broken install.
    case unavailable
}

/// The live surfaces the owner has open: the shared browser sheet or
/// panel, the desktop stream, or both.
public struct LiveOpenSurfaces: OptionSet, Sendable, Hashable {
    public let rawValue: Int

    public init(rawValue: Int) {
        self.rawValue = rawValue
    }

    public static let browser = LiveOpenSurfaces(rawValue: 1 << 0)
    public static let desktop = LiveOpenSurfaces(rawValue: 1 << 1)
}

/// What happens to the live view when the connection changes. Pure, so
/// the rule that a short engine restart never closes what the owner was
/// watching, and never opens what they were not, is a unit test.
///
/// While offline, a surface the owner has open stays open and its
/// `LiveClient` keeps retrying with its capped backoff, showing the
/// reconnecting state; when maxd answers again, a stream that ended in
/// the meantime opens again. Closing a surface stops it for good, and an
/// unavailable connection drops everything: reconnecting cannot fix it.
public enum LiveOfflineHold {

    /// The open surfaces that stay open in `phase`: every one while
    /// connected or offline, none while unavailable. Never adds a surface
    /// the owner did not have open.
    public static func surfaces(
        open: LiveOpenSurfaces, phase: LiveConnectionPhase
    ) -> LiveOpenSurfaces {
        switch phase {
        case .connected, .offline:
            return open
        case .unavailable:
            return []
        }
    }

    /// Whether the live view (the iPhone's Live view segment, the Mac's
    /// live panel) stays on screen in `phase`. Connected, it always can;
    /// offline, only while it holds an open surface, so a live view with
    /// nothing open shows why there is no connection instead; unavailable,
    /// never.
    public static func keepsLiveView(
        open: LiveOpenSurfaces, phase: LiveConnectionPhase
    ) -> Bool {
        switch phase {
        case .connected:
            return true
        case .offline:
            return !surfaces(open: open, phase: phase).isEmpty
        case .unavailable:
            return false
        }
    }

    /// Whether an open stream keeps retrying in `phase`. Once the owner
    /// closed it, nothing retries; offline, it does, so it resumes on its
    /// own when the engine is back.
    public static func keepsRetrying(
        ownerClosed: Bool, phase: LiveConnectionPhase
    ) -> Bool {
        guard !ownerClosed else { return false }
        return phase != .unavailable
    }

    /// Whether the open streams open again on the change from `previous`
    /// to `current`: maxd answers again after being offline, and the owner
    /// still has something open. A stream that ended while the engine was
    /// restarting (a normal close at shutdown, the browser not up yet)
    /// would otherwise stay on its last notice.
    public static func resumes(
        from previous: LiveConnectionPhase,
        to current: LiveConnectionPhase,
        open: LiveOpenSurfaces
    ) -> Bool {
        previous == .offline && current == .connected && !open.isEmpty
    }
}
