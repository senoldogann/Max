import Foundation

/// The Never ask state behind the pill (tasks 830, 933): the
/// session reads the gate's policy into the shared store, forced
/// on appear/foreground, throttled from the watch poll (no
/// `policy_changed` event yet; it should call this when it lands).
extension ChatSession {

    /// Refetches the policy into the shared store: forced always,
    /// unforced when due, one at a time. An engine not listing
    /// `never_ask` reads known off, never asked; before the first
    /// version answer the pill stays checking. Failure records
    /// checking; cancellation records nothing.
    func refreshNeverAsk(force: Bool = false, now: Date = .now) async {
        guard !isDiscarded, let engineInfo else { return }
        let endpoint = client.endpoint
        guard engineInfo.supports(.neverAsk) else {
            neverAskStore.recordSupport(false, endpoint: endpoint)
            return
        }
        neverAskStore.recordSupport(true, endpoint: endpoint)
        guard force || neverAskRefreshDue(
            lastAttempt: neverAskLastAttempt, now: now,
            interval: neverAskPillRefreshInterval
        ) else { return }
        guard neverAskGate.ask() else { return }
        while true {
            neverAskLastAttempt = .now
            let fetched = try? await client.policy()
            if Task.isCancelled {
                neverAskGate.finishCancelled()
                return
            }
            if !isDiscarded {
                if let fetched {
                    neverAskStore.record(fetched, endpoint: endpoint)
                } else {
                    neverAskStore.recordFailure(endpoint: endpoint)
                }
            }
            guard neverAskGate.finish() else { return }
        }
    }
}
