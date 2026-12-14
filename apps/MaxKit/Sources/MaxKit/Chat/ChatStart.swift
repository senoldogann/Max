import Foundation
import os

/// What the chat shows after `start()`, as a pure function of the connection
/// attempt and the cache on disk.
public enum ChatStartState: Equatable, Sendable {
    /// maxd answered: the live transcript, not read-only.
    case live(messages: [ChatMessage])
    /// maxd did not answer but a cache exists: the cached transcript, read-only,
    /// with the connection error still shown and why it failed.
    case readOnly(
        messages: [ChatMessage], savedAt: Date, error: String, reason: UnreachableReason
    )
    /// maxd did not answer and there is no usable cache: the error, on the
    /// transcript as it was.
    case failed(error: String)
}

let chatCacheLogger = Logger(subsystem: "dev.senoldogan.max", category: "ChatCache")

/// What the connection attempt in `start()` found.
public enum ChatConnection: Equatable, Sendable {
    /// maxd answered with the conversation's messages.
    case connected([ChatMessage])
    /// maxd did not answer; the error's words and why it failed.
    case unreachable(error: String, reason: UnreachableReason)
    /// maxd answered with an error, so the failure is not a lost engine:
    /// a rejected token or a response the app could not read. The
    /// error's words.
    case failed(String)
}

/// The cache on disk, as the start resolution reads it.
public enum ChatCacheLoad: Equatable, Sendable {
    /// No cache file exists.
    case none
    /// The cached chat.
    case cache(ChatCache)
    /// The cache could not be read or decoded; the message is shown.
    case failed(String)
}

/// The state `start()` leaves the session in, from the connection attempt and the
/// cache on disk. A live connection wins over any cache; without one, the cache
/// shows read-only, and without a cache the error stands alone.
public func resolveChatStart(
    connection: ChatConnection,
    cache: ChatCacheLoad
) -> ChatStartState {
    switch connection {
    case .connected(let messages):
        return .live(messages: messages)
    case .failed(let error):
        return .failed(error: error)
    case .unreachable(let error, let reason):
        switch cache {
        case .none:
            return .failed(error: error)
        case .failed(let cacheError):
            return .failed(error: cacheError)
        case .cache(let cached):
            do {
                let messages = try chatMessages(from: cached.messages)
                return .readOnly(
                    messages: messages, savedAt: cached.savedAt, error: error, reason: reason
                )
            } catch {
                return .failed(error: ownerFacingErrorText(for: error))
            }
        }
    }
}

/// What one cold start left, with its version check for the root that
/// connects with it. `applied` is the start that set the chat; a root
/// routes its failure to the offline or unavailable state as before.
/// `superseded` is a start a newer selection replaced while it was in
/// flight: its result was dropped, the newer selection owns the
/// connection, and a root routes only a success's update gate from it,
/// never its failure (task 356).
public enum ChatStartOutcome: Sendable {
    case applied(Result<VersionOut, any Error>)
    case superseded(Result<VersionOut, any Error>)

    /// The version check either way.
    public var server: Result<VersionOut, any Error> {
        switch self {
        case .applied(let server), .superseded(let server):
            return server
        }
    }
}

