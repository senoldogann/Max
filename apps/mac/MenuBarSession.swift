import Foundation
import MaxKit
import Observation

/// The menu bar item's state: the last poll, the status, and the result of
/// the last stop, kept in a `MenuBarState` for the current opening of the menu.
///
/// It keeps its own `MaxClient` so the menu works before, and without, the main
/// window; a failed refresh reads as "Max is not running", which the status
/// line already says, so the failure itself has no line of its own.
@MainActor
@Observable
final class MenuBarSession {
    private(set) var state = MenuBarState()
    private(set) var isStopping = false

    private var client: MaxClient?

    /// The status line for the last poll.
    var status: MenuBarStatus { state.status }

    /// The result of the last stop while the menu stays open.
    var resultText: String? { state.resultText }

    /// Reads the device token and makes the client, once. Without a token
    /// maxd has not started yet, and the status says Max is not running.
    func connect() {
        if client != nil { return }
        do {
            client = try MacConnection.localClient()
        } catch {
            // No readable device token: maxd has not started. `refresh()`
            // records `.notRunning` for a missing client, and that is
            // where the owner sees it.
            client = nil
        }
    }

    /// Reads the runs in flight. A failure keeps the menu usable; a result
    /// that arrives after the menu closed is dropped.
    func refresh() async {
        let opening = state.opening
        connect()
        guard let client else {
            // No readable token, so no poll is possible: that is a real "not running".
            state.record(.notRunning, from: opening)
            return
        }
        do {
            let runs = try await client.listActiveRuns()
            state.record(.reachable(runs), from: opening)
        } catch {
            // maxd may have restarted with a new token: read it on the next poll.
            self.client = nil
            state.record(.notRunning, from: opening)
        }
    }

    /// Forgets the last poll when the menu closes: the bar glyph is only
    /// refreshed while the menu is open, so a kept state would go stale.
    func forgetStatus() {
        state.forget()
    }

    /// Stops every run in flight, then reads the list again. When the menu
    /// closed meanwhile, the stop still finishes but writes no status or result.
    func stopEverything() async {
        guard let client, !isStopping else { return }
        let opening = state.opening
        isStopping = true
        state.recordStopResult(nil, from: opening)
        let resultText: String
        do {
            let stopped = try await client.stopAllRuns()
            resultText =
                stopped.isEmpty
                ? String(localized: "Nothing was running.")
                : String(localized: "Stopped \(stopped.count) tasks.")
        } catch {
            resultText = localEngineErrorText(for: error)
        }
        isStopping = false
        state.recordStopResult(resultText, from: opening)
        guard state.opening == opening else { return }
        await refresh()
    }
}
