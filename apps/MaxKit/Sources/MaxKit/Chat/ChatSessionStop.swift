import Foundation

/// The composer's stop control: ends the reply Max is writing in this chat.
///
/// Stopping only asks the engine; the run's own event stream then ends it
/// with its stopped caption, the same way a stop from the menu bar does.
extension ChatSession {

    /// How many times a stop that never reached the engine is sent, and the
    /// first pause between tries (doubled each time).
    static let stopAttempts = 3
    static let stopFirstBackoff: Duration = .milliseconds(400)

    /// The run this chat is following, or nil when no reply is running.
    public var runningRunID: String? {
        guard transcript.isRunning, let owner = transcript.runOwnerMessageID else { return nil }
        return transcript.messages.first(where: { $0.id == owner })?.runID
    }

    /// Whether the stop control shows: a reply is running in this chat.
    public var canStopRun: Bool {
        !isReadOnly && runningRunID != nil
    }

    /// Asks the engine to stop the running reply. A stop that cannot reach
    /// the engine is retried with backoff; one the engine answers as already
    /// finished or unknown is done, since nothing is left to stop. Any other
    /// failure shows under the transcript of the chat that was stopped
    /// whenever that chat and run are open when the failure arrives, and
    /// is logged otherwise. The in-flight stop names its run (task 430):
    /// a second tap on the same run sends no second stop, and another
    /// run's stop is never blocked by it.
    public func stopCurrentRun() async {
        guard let runID = runningRunID, stoppingRunID != runID else { return }
        stoppingRunID = runID
        defer { if stoppingRunID == runID { stoppingRunID = nil } }
        let stoppedConversationID = conversationID
        do {
            try await stopWithRetry(runID: runID)
        } catch {
            if isConnectionError(error) {
                await applyConnectionSignal(.unreachable, error: error, saveCache: true)
            } else if !isFinishedRun(error) {
                // The owner opened another chat, or another run started,
                // while the stop was retried: the failure belongs to the
                // run that was stopped, not to what is open now.
                guard conversationID == stoppedConversationID, runningRunID == runID else {
                    dropStaleLoad("stop", failure: error)
                    return
                }
                transcript.failure = ownerFacingErrorText(for: error)
            }
        }
    }

    private func stopWithRetry(runID: String) async throws {
        var delay = Self.stopFirstBackoff
        for attempt in 1...Self.stopAttempts {
            do {
                try await client.stopRun(id: runID)
                return
            } catch {
                guard isConnectionError(error), attempt < Self.stopAttempts else { throw error }
                chatCacheLogger.warning(
                    "Stop request did not reach maxd, retrying (attempt \(attempt, privacy: .public))"
                )
                try await Task.sleep(for: delay)
                delay *= 2
            }
        }
    }
}

/// Whether the engine answered that the run is already over (409) or gone
/// (404): the stop has nothing left to do.
private func isFinishedRun(_ error: Error) -> Bool {
    guard let clientError = error as? MaxClientError, case .http(let status, _) = clientError else {
        return false
    }
    return status == 404 || status == 409
}
