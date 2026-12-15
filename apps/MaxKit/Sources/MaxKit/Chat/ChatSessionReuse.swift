import Foundation

/// A reconnect may retain a chat only for the same credential and endpoint.
struct ChatReconnectIdentity: Equatable {
    let baseURL: URL
    let token: String
}

/// The compatible version authenticated by the completed recovery, or nil
/// when the root still needs to start a new chat client.
func recoveredChatVersion(
    trigger: ReconnectTrigger,
    existing: ChatReconnectIdentity,
    candidate: ChatReconnectIdentity,
    authenticatedRecovery: VersionOut?
) -> VersionOut? {
    guard trigger == .engineBack, existing == candidate,
        let authenticatedRecovery,
        updateSide(compatibility(server: authenticatedRecovery, client: .current)) == nil
    else { return nil }
    return authenticatedRecovery
}

/// The disposition of a manual retry for an existing offline chat.
public enum OfflineChatRetry: Equatable, Sendable {
    case keepOffline
    case recovered(VersionOut)
    case startReplacement
}

/// Where a root's reconnect lands after an offline chat's manual retry.
public enum OfflineRetryLanding: Equatable, Sendable {
    /// Still offline: keep the offline root and its chat.
    case keepOffline
    /// The chat recovered: keep it and rebuild only the other sessions.
    case retain
    /// Start a replacement chat, as a cold start does.
    case replace
    /// Something else took over during the retry; install nothing.
    /// `unavailable` ends the attempt so queued triggers are dropped.
    case endAttempt(unavailable: Bool)
}

/// Sorts a retry's result against what changed while it awaited: a
/// cancelled attempt, leaving pairing, a swapped chat or a root that is no
/// longer offline all end the attempt instead of reinstalling sessions.
public func offlineRetryLanding(
    _ result: OfflineChatRetry, isCancelled: Bool, isLeavingPairing: Bool,
    sameChat: Bool, stillOffline: Bool, isUnavailable: Bool
) -> OfflineRetryLanding {
    guard !isCancelled, !isLeavingPairing, sameChat, stillOffline else {
        return .endAttempt(unavailable: isLeavingPairing || isUnavailable)
    }
    switch result {
    case .keepOffline: return .keepOffline
    case .recovered: return .retain
    case .startReplacement: return .replace
    }
}

func canRetryOfflineChat(
    trigger: ReconnectTrigger, existing: ChatReconnectIdentity,
    candidate: ChatReconnectIdentity, state: ChatConnectionState
) -> Bool {
    trigger == .engineBack && existing == candidate && state == .lost
}

extension ChatSession {
    /// Lets both roots restore their other sessions without replacing the
    /// already recovered chat or reloading its draft, selection and outbox.
    public func recoveredVersion(
        for candidate: MaxClient, trigger: ReconnectTrigger
    ) -> VersionOut? {
        guard isConnected, !isReadOnly, !isDiscarded, connectionState == .live else { return nil }
        return recoveredChatVersion(
            trigger: trigger,
            existing: reconnectIdentity(client), candidate: reconnectIdentity(candidate),
            authenticatedRecovery: authenticatedRecovery
        )
    }

    /// Probe with the existing watch and its own selection. Staying
    /// offline never publishes a disposable, unstarted replacement.
    public func retryOfflineChat(
        for candidate: MaxClient, trigger: ReconnectTrigger
    ) async -> OfflineChatRetry {
        if let version = recoveredVersion(for: candidate, trigger: trigger) {
            return .recovered(version)
        }
        guard !isDiscarded, conversationID != nil || landedOnNewConversation,
            canRetryOfflineChat(
                trigger: trigger, existing: reconnectIdentity(client),
                candidate: reconnectIdentity(candidate), state: connectionState
            )
        else { return .startReplacement }

        await pollOnce()
        guard !isDiscarded else { return .startReplacement }
        if let version = recoveredVersion(for: candidate, trigger: trigger) {
            return .recovered(version)
        }
        return connectionState == .lost ? .keepOffline : .startReplacement
    }

    private func reconnectIdentity(_ transport: MaxClient) -> ChatReconnectIdentity {
        ChatReconnectIdentity(baseURL: transport.baseURL, token: transport.deviceToken)
    }
}
