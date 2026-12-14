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

extension ChatSession {
    /// Lets both roots restore their other sessions without replacing the
    /// already recovered chat or reloading its draft, selection and outbox.
    public func recoveredVersion(
        for candidate: MaxClient, trigger: ReconnectTrigger
    ) -> VersionOut? {
        guard isConnected, !isReadOnly, !isDiscarded, connectionState == .live else { return nil }
        return recoveredChatVersion(
            trigger: trigger,
            existing: ChatReconnectIdentity(baseURL: client.baseURL, token: client.deviceToken),
            candidate: ChatReconnectIdentity(baseURL: candidate.baseURL, token: candidate.deviceToken),
            authenticatedRecovery: authenticatedRecovery
        )
    }
}
