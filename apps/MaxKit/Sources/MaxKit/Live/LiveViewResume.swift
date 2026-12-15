import Foundation

// maxd answering again after a short restart: the live models open their
// stream again for the views still showing them (`LiveOfflineHold.resumes`
// decides when). A stream that kept retrying through the restart is left
// alone; one that ended while the engine was away (a normal close at
// shutdown, the browser not up yet) opens again on the same model, so the
// view swaps its notice for frames without being rebuilt.

extension LiveViewModel {
    /// Opens the stream again for its owners when it ended; a running
    /// stream, or one no view owns any more, is left alone.
    public func resumeAfterReconnect() async {
        await retry()
    }
}

extension DesktopLiveViewModel {
    /// Restarts the stream the view still wants when it ended, and asks
    /// for a fresh key frame when it kept running; a stream the owner
    /// stopped stays stopped.
    public func resumeAfterReconnect() async {
        await returnedFromBackground()
    }
}

extension MaxClient {
    /// Whether `other` talks to the same maxd with the same device token,
    /// so live models made from this client still stream for `other`: a
    /// restarted engine keeps its address and its token while it verifies.
    public nonisolated func servesSameEndpoint(as other: MaxClient) -> Bool {
        baseURL == other.baseURL && deviceToken == other.deviceToken
    }
}
