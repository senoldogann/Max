import Foundation
import MaxKit
import Observation

/// The menu bar item's state: the runs in flight, the status, and the result of
/// the last stop.
///
/// It keeps its own `MaxClient` so the menu works before, and without, the main
/// window; a failed refresh reads as "Max is not running".
@MainActor
@Observable
final class MenuBarSession {
    private(set) var runs: [ActiveRun] = []
    private(set) var isConnected = false
    /// True once a poll has finished, so the menu tells "no answer yet" from "maxd is down".
    private(set) var hasPolled = false
    private(set) var errorText: String?
    private(set) var isStopping = false
    private(set) var resultText: String?

    private var client: MaxClient?

    /// The status line for the current connection and run count.
    var status: MenuBarStatus {
        menuBarStatus(hasPolled: hasPolled, isConnected: isConnected, activeRuns: runs)
    }

    /// Reads the device token and makes the client, once.
    func connect() async {
        if client != nil { return }
        guard let baseURL = MacConnection.engineURL else {
            preconditionFailure("the engine URL literal is invalid")
        }
        do {
            let token = try LocalDeviceToken.read(
                dataDirectory: LocalDeviceToken.defaultDataDirectory()
            )
            client = MaxClient(baseURL: baseURL, deviceToken: token, session: .shared, diagnostics: .shared)
            errorText = nil
        } catch {
            isConnected = false
            errorText = ownerFacingErrorText(for: error)
        }
    }

    /// Reads the runs in flight. A failure keeps the menu usable and says why.
    func refresh() async {
        await connect()
        guard let client else {
            // No readable token, so no poll is possible: that is a real "not running".
            hasPolled = true
            return
        }
        do {
            runs = try await client.listActiveRuns()
            isConnected = true
            errorText = nil
        } catch {
            runs = []
            isConnected = false
            errorText = ownerFacingErrorText(for: error)
        }
        hasPolled = true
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
                : String(localized: "Stopped \(stopped.count) runs.")
        } catch {
            resultText = ownerFacingErrorText(for: error)
        }
        isStopping = false
        await refresh()
    }
}
