import Foundation

/// Whether the chat can reach maxd, as the connection watch observes it.
///
/// This is reachability, not the chat's UI state: `isConnected` and
/// `isReadOnly` on the session are what the screen shows, and `start()` sets
/// those from the cold connect. The watch only moves this state, and the
/// session applies the flags when it changes.
public enum ChatConnectionState: Equatable, Sendable {
    /// maxd answered an authenticated call.
    case live
    /// maxd did not answer: the chat shows its cached history read-only.
    case lost
    /// maxd answered but rejected the device token, so a fresh client is
    /// needed: the app reconnects with the token maxd last wrote instead
    /// of polling with one maxd no longer accepts.
    case staleToken
}

/// What one probe of maxd found.
///
/// Any HTTP answer means maxd is up, even a 500: the engine answered. Only a
/// transport failure means it is gone, and only a 401 means the token is.
public enum ConnectionSignal: Equatable, Sendable {
    /// An authenticated call answered.
    case reachable
    /// The request never reached maxd.
    case unreachable
    /// maxd answered 401: it is up, but this token is no longer accepted.
    case unauthorized
}

/// The connection state after one signal, as a pure function of the state
/// and the signal. A reachable engine is live whatever the state was; a
/// rejected token always needs a fresh client; anything else unreachable
/// is lost.
///
/// The watch feeds this one signal at a time: a successful poll is
/// `.reachable`, two failed polls in a row are one `.unreachable`, and a
/// 401 is `.unauthorized`. The session reloads the conversation on the
/// lost-to-live step, so the state alone never promises fresh messages.
public func resolveConnectionTransition(
    state: ChatConnectionState,
    signal: ConnectionSignal
) -> ChatConnectionState {
    switch (state, signal) {
    case (_, .reachable):
        return .live
    case (_, .unauthorized):
        return .staleToken
    case (.live, .unreachable):
        return .lost
    case (.lost, .unreachable):
        return .lost
    case (.staleToken, .unreachable):
        return .lost
    }
}
