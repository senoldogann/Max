import Foundation

/// What a root does when its chat's connection state moves, as a pure
/// decision the stable root observes (task 728, item 2): the observer
/// used to live in the chat column, so disconnecting, moving to
/// Activity and recovering there never promoted the root back.
public enum RootConnectionPromotion: Equatable, Sendable {
    case none
    /// A live root whose chat lost maxd keeps the chat offline.
    case switchToOffline
    /// A fresh client is needed: stale token or another API version.
    case reconnect
    /// An offline chat answered again: reconnect fully so the other
    /// destinations' sessions come back with it.
    case recoverOfflineChat
}

/// The promotion for one connection-state move. `isReady` and
/// `isOffline` are the root's own connection cases; every other root
/// state (starting, needs update, unavailable) promotes nothing.
public func rootConnectionPromotion(
    isReady: Bool, isOffline: Bool, state: ChatConnectionState
) -> RootConnectionPromotion {
    if isReady {
        switch state {
        case .lost: return .switchToOffline
        case .staleToken, .updateNeeded: return .reconnect
        case .live: return .none
        }
    }
    if isOffline {
        switch state {
        case .staleToken, .updateNeeded: return .reconnect
        case .live, .lost: return .none
        }
    }
    return .none
}

/// The promotion when the chat's connected flag moves: only an offline
/// root whose chat answered again recovers, whichever destination is
/// on screen when it happens.
public func rootConnectionPromotion(
    isOffline: Bool, isConnected: Bool
) -> RootConnectionPromotion {
    isOffline && isConnected ? .recoverOfflineChat : .none
}
