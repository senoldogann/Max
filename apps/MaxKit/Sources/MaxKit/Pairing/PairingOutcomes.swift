import Foundation

public enum PairingWaitDecision: Equatable, Sendable {
    case approved
    case keepWaiting
    case refused
    case paused
}

/// The Mac's answer decides the outcome. The iPhone's polling budget only
/// decides when to pause, not whether the Mac approved the device.
public func pairingWaitDecision(answer: Result<VersionOut, any Error>) -> PairingWaitDecision {
    switch answer {
    case .success:
        return .approved
    case .failure(let error):
        if (error as? MaxClientError) == .deviceTokenRejected { return .refused }
        if isCancellation(error) { return .paused }
        if isWaitingForApproval(error) || isConnectionError(error) { return .keepWaiting }
        if case .http(let status, _) = error as? MaxClientError, status >= 500, status < 600 {
            return .keepWaiting
        }
        return .paused
    }
}

public enum UnpairOutcome: Equatable, Sendable {
    case forget
    case retry
    case failed
}

/// Classifies the response to an explicit self-removal. The caller still
/// has to match its captured pairing against the current Keychain tuple.
public func unpairOutcome(for error: (any Error)?) -> UnpairOutcome {
    guard let error else { return .forget }
    if (error as? MaxClientError) == .deviceTokenRejected { return .forget }
    if isConnectionError(error) { return .retry }
    if case .http(let status, _) = error as? MaxClientError,
        status == 401 || (500..<600).contains(status)
    {
        return .retry
    }
    return .failed
}

private func isCancellation(_ error: any Error) -> Bool {
    error is CancellationError || (error as? URLError)?.code == .cancelled
}

extension MaxClient {
    /// Compare local clients without exporting credentials.
    public nonisolated func usesSameDevice(as other: MaxClient) -> Bool {
        baseURL == other.baseURL && deviceToken == other.deviceToken
    }

    /// Compare without exposing the bearer outside MaxKit.
    public nonisolated func matchesPairing(_ credentials: PairedCredentials) -> Bool {
        baseURL == credentials.baseURL && deviceToken == credentials.token
    }
}
