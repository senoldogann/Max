import Foundation

/// The Never ask state behind the composer's pill (task 830): the
/// session reads the same policy the engine's gate reads, so the pill
/// cannot claim a mode the gate is not in. Freshness is a refetch
/// when the chat appears and when the app returns to the foreground
/// (both forced), plus a throttled refetch from the connection
/// watch's poll, so a toggle on another device reaches an open chat
/// within `neverAskPillRefreshInterval`. The engine has no
/// `policy_changed` live event yet; when it lands, it should call
/// `refreshNeverAsk(force:)` here instead of the poll throttle.
extension ChatSession {

    /// Refetches the policy and records its Never ask mode. A forced
    /// refresh (appear, foreground) always fetches; an unforced one
    /// (the watch poll) fetches only when the last attempt is old
    /// enough. One fetch runs at a time: a request during one makes
    /// it fetch once more when it ends, so the last fetch starts
    /// after the last request. An engine that does not list
    /// `never_ask` is never asked and reads as off; before the first
    /// version answer nothing is fetched and the state stays
    /// unknown, which the first poll then settles. A failed fetch
    /// keeps the last known state.
    func refreshNeverAsk(force: Bool = false, now: Date = .now) async {
        guard !isDiscarded else { return }
        guard let engineInfo else { return }
        guard engineInfo.supports(.neverAsk) else {
            neverAskOn = false
            return
        }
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
                neverAskOn = neverAskStateAfterRefresh(
                    current: neverAskOn, fetched: fetched?.neverAsk
                )
            }
            guard neverAskGate.finish() else { return }
        }
    }
}
