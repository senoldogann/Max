import SwiftUI

/// The one stream registration the mini player holds, as a pure value: at
/// most one at a time, and every register paired with an unregister.
///
/// The shared models refcount their owners (`LiveStreamOwners`), so each
/// `start()` must be matched by exactly one `stop()` or the browser stream
/// or desktop capture never ends. The player used to register again on
/// every inactive-to-active change (Control Center, a notification banner)
/// without having let go, leaking one owner each time; the lease answers
/// a repeat with no step at all.
public struct LiveMiniStreamLease: Equatable, Sendable {
    /// One thing the player must do to a shared model.
    public enum Step: Equatable, Sendable {
        case register(LiveWatchKind)
        case unregister(LiveWatchKind)
    }

    /// The stream the player owns right now, or nil.
    public private(set) var held: LiveWatchKind?

    public init() {}

    /// The player shows `kind`: register it unless it is already held,
    /// handing back a different one first so the player never holds two.
    public mutating func want(_ kind: LiveWatchKind) -> [Step] {
        if held == kind { return [] }
        var steps: [Step] = []
        if let held { steps.append(.unregister(held)) }
        held = kind
        steps.append(.register(kind))
        return steps
    }

    /// The player left, or the app went to the background: hand back what
    /// is held. A repeat hands back nothing.
    public mutating func release() -> [Step] {
        guard let held else { return [] }
        self.held = nil
        return [.unregister(held)]
    }

    /// The scene phase moved. Backgrounding hands the stream back so
    /// capture ends while the app is away; becoming active owns it again
    /// only if it was handed back. Inactive changes nothing.
    public mutating func scenePhaseChanged(to phase: ScenePhase, kind: LiveWatchKind) -> [Step] {
        switch phase {
        case .background: return release()
        case .active: return want(kind)
        default: return []
        }
    }
}
