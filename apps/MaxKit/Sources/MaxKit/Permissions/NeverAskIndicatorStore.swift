import Foundation
import Observation

/// The shared Never ask indicator state (task 933): chat and
/// Permissions both write it, so a toggle here moves the pill at
/// once. This publishes changes and runs the expiry timer.
@MainActor
@Observable
public final class NeverAskIndicatorStore {
    public static let shared = NeverAskIndicatorStore()
    public private(set) var state = NeverAskIndicatorState()
    @ObservationIgnored private var expiryTask: Task<Void, Never>?

    init() {}

    public func indicator(forEndpoint endpoint: String) -> NeverAskIndicator {
        state.indicator(forEndpoint: endpoint, now: .now)
    }

    /// A policy the engine answered (read, toggle, or row change).
    func record(_ policy: PermissionPolicy, endpoint: String) {
        apply(state.recording(
            on: policy.neverAsk, revision: policy.revision,
            endpoint: endpoint, at: .now
        ))
    }

    func recordFailure(endpoint: String) {
        apply(state.recordingFailure(endpoint: endpoint))
    }
    func recordSupport(_ supported: Bool, endpoint: String) {
        apply(state.recordingSupport(supported, endpoint: endpoint))
    }

    private func apply(_ next: NeverAskIndicatorState) {
        guard next != state else { return }
        state = next
        expiryTask?.cancel()
        expiryTask = nil
        guard let reading = next.reading,
            !next.lastAttemptFailed, !next.verificationExpired
        else { return }
        let expiry = reading.verifiedAt.addingTimeInterval(neverAskVerificationExpiry)
        expiryTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow) + 0.1))
            guard !Task.isCancelled, let self, state == next else { return }
            state.verificationExpired = true
        }
    }
}
