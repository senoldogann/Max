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
