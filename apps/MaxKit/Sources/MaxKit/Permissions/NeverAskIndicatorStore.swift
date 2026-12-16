import Foundation
import Observation

/// The shared Never ask indicator state (tasks 933, 937): chat
/// and Permissions both write it, so a toggle here moves the pill
/// at once. It is bound to the current paired client: a session
/// or the Permissions screen binds its client when it takes over,
/// a genuine replacement at the same address starts unverified,
/// and the replaced client's late answers are ignored. This
/// publishes changes and runs the expiry timer.
@MainActor
@Observable
public final class NeverAskIndicatorStore {
    public static let shared = NeverAskIndicatorStore()
    public private(set) var state = NeverAskIndicatorState()
    @ObservationIgnored private var expiryTask: Task<Void, Never>?

    init() {}

    /// The current paired client taking over; the same client
    /// again changes nothing.
    func bind(to client: MaxClient) {
        apply(state.binding(to: client.connectionGeneration))
    }

    public func indicator(for client: MaxClient) -> NeverAskIndicator {
        state.indicator(for: client.connectionGeneration, now: .now)
    }

    /// A policy the engine answered (read, toggle, or row change).
    func record(_ policy: PermissionPolicy, client: MaxClient) {
        apply(state.recording(
            on: policy.neverAsk, revision: policy.revision,
            connection: client.connectionGeneration, at: .now
        ))
    }

    func recordFailure(client: MaxClient) {
        apply(state.recordingFailure(connection: client.connectionGeneration))
    }
    /// `at` is when the version answer was fetched, not now: a
    /// cached copy replayed on foreground keeps its age, so it
    /// cannot override fresher policy evidence (task 943).
    func recordSupport(_ supported: Bool, client: MaxClient, at: Date) {
        apply(state.recordingSupport(
            supported, connection: client.connectionGeneration, at: at))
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
