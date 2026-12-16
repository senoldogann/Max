import MaxKit
import SwiftUI

/// The sessions one connection runs. Built once per connection, at launch,
/// after pairing or on a reconnect, never in a view's body or initializer:
/// SwiftUI re-creates views freely, and each throwaway set would build a
/// speech synthesizer, a dictation model and a device-proof key store.
@MainActor
struct IOSSessions {
    let chat: ChatSession?
    let sideChats: SideChatList?
    let goals: GoalsSession?
    let feed: FeedSession?
    let ideas: IdeasSession?

    /// No sessions: unpaired, or unavailable.
    static let none = IOSSessions(chat: nil, sideChats: nil, goals: nil, feed: nil, ideas: nil)

    /// The sessions for one client.
    ///
    /// A goal the owner marks done plays the chat avatar's `goal_achieved`
    /// once: the goals session reports it, and the chat owns the reaction
    /// queue the avatar reads.
    static func make(client: MaxClient, retainingChat: ChatSession?) -> IOSSessions {
        let chat = retainingChat ?? ChatSession(
            client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory(),
            lastReached: LastReachedStore(defaults: .standard)
        )
        let goals = GoalsSession(client: client)
        goals.onGoalAchieved = { [weak chat] in chat?.addReaction(.goalAchieved) }
        return IOSSessions(
            chat: chat,
            sideChats: SideChatList(client: client),
            goals: goals,
            feed: FeedSession(client: client, limit: 50),
            ideas: IdeasSession(client: client)
        )
    }

    /// The sessions a connection starts with: all of them for a client, the
    /// chat alone offline, none otherwise.
    static func make(for connection: IOSConnection) -> IOSSessions {
        switch connection {
        case .connected(let client, _):
            return make(client: client, retainingChat: nil)
        case .offline(let session, _):
            return IOSSessions(chat: session, sideChats: nil, goals: nil, feed: nil, ideas: nil)
        case .unpaired, .unavailable:
            return .none
        }
    }
}

/// The connection the app launches with and its sessions, read once: the
/// app holds it in state, so a re-run of the app's body reads no Keychain
/// item and builds no session.
@MainActor
struct IOSLaunch {
    let connection: IOSConnection
    let sessions: IOSSessions

    static func connect() -> IOSLaunch {
        let connection = IOSConnection.connect()
        return IOSLaunch(connection: connection, sessions: .make(for: connection))
    }
}
