import Foundation
import MaxKit
import Observation

/// The menu bar item's state: the runs in flight, the status, and the result of
/// the last stop.
///
/// It keeps its own `MaxClient` so the menu works before, and without, the main
/// window; a failed refresh reads as "Max is not running", which the status
/// line already says, so the failure itself has no line of its own.
@MainActor
@Observable
final class MenuBarSession {
    private(set) var runs: [ActiveRun] = []
    private(set) var isConnected = false
    /// True once a poll has finished, so the menu tells "no answer yet" from "maxd is down".
    private(set) var hasPolled = false
    private(set) var isStopping = false
    private(set) var resultText: String?

    private var client: MaxClient?

    /// The status line for the current connection and run count.
    var status: MenuBarStatus {
        menuBarStatus(hasPolled: hasPolled, isConnected: isConnected, activeRuns: runs)
    }

    /// Reads the device token and makes the client, once. Without a token
    /// maxd has not started yet, and the status says Max is not running.
    func connect() {
        if client != nil { return }
        do {
            client = try MacConnection.localClient()
        } catch {
            isConnected = false
        }
    }

    /// Reads the runs in flight. A failure keeps the menu usable.
    func refresh() async {
        connect()
        guard let client else {
            // No readable token, so no poll is possible: that is a real "not running".
            hasPolled = true
            return
        }
        do {
            runs = try await client.listActiveRuns()
            isConnected = true
        } catch {
            runs = []
            isConnected = false
            // maxd may have restarted with a new token: read it on the next poll.
            self.client = nil
        }
        hasPolled = true
    }

    /// Forgets the last poll when the menu closes: the bar glyph is only
    /// refreshed while the menu is open, so a kept state would go stale.
    func forgetStatus() {
        hasPolled = false
        runs = []
        resultText = nil
    }

    /// Stops every run in flight, then reads the list again.
    func stopEverything() async {
        guard let client, !isStopping else { return }
        isStopping = true
        resultText = nil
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
        await refresh()
    }
}
