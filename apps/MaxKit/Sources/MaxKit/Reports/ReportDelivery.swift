import Foundation

/// The client a problem report leaves with, read when Send is tapped.
///
/// A report describes the moment its sheet opened, but it is delivered
/// with the connection as it stands at Send: a sheet opened while Max
/// was unreachable, sent after the connection came back, delivers at
/// once instead of waiting in the outbox for the next launch or
/// reconnect. The root hands over the usable client when the connection
/// becomes usable and takes it back when the connection is lost; in
/// between, every send and every flush uses it.
///
/// One per app, on the main actor. Taking the client and giving it up
/// are both synchronous, so they take effect in the order the root
/// calls them. Only the flush and the send wait, and each reads the
/// client when it starts: a flush that starts after the connection was
/// lost sends nothing.
@MainActor
public final class ReportDelivery {
    private let outbox: ReportOutbox
    /// The client of the usable connection, or nil while there is none.
    private var client: MaxClient?

    public init(outbox: ReportOutbox) {
        self.outbox = outbox
    }

    /// The connection became usable with this client: sends and flushes
    /// use it from now on.
    public func connectionUsable(client: MaxClient) {
        self.client = client
    }

    /// The connection is no longer usable: sends queue, and a flush
    /// sends nothing, until the next `connectionUsable`.
    public func connectionLost() {
        client = nil
    }

    /// Tries the queued reports with the usable connection's client.
    /// Without one nothing is sent. A report sent while the flush runs
    /// is picked up by it rather than left for the next one.
    public func flushQueued(now: Date) async {
        guard let client else { return }
        _ = await outbox.flush(client: client, versionsMatch: true, now: now)
    }

    /// Queues the report and, while the connection is usable, delivers
    /// it at once with the current client.
    public func send(_ report: ProblemReport, now: Date) async throws -> ReportSendResult {
        try await outbox.send(report, client: client, versionsMatch: client != nil, now: now)
    }
}
