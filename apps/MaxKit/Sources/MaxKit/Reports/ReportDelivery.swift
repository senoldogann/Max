import Foundation

/// The client a problem report leaves with, read when Send is tapped.
///
/// A report describes the moment its sheet opened, but it is delivered
/// with the connection as it stands at Send: a sheet opened while Max
/// was unreachable, sent after the connection came back, delivers at
/// once instead of waiting in the outbox for the next launch or
/// reconnect. The root hands over the usable client when the connection
/// becomes usable (which also flushes what is queued) and takes it back
/// when the connection is lost; in between, every send uses it.
///
/// One per app, on the main actor, so the root's hooks and Send see the
/// same client in the order they happen.
@MainActor
public final class ReportDelivery {
    private let outbox: ReportOutbox
    /// The client of the usable connection, or nil while there is none.
    private var client: MaxClient?

    public init(outbox: ReportOutbox) {
        self.outbox = outbox
    }

    /// The connection became usable with this client: sends use it from
    /// now on, and the queued reports are flushed with it. The client is
    /// taken before the flush, so a report sent while the flush runs is
    /// picked up by it rather than left for the next one.
    public func connectionUsable(client: MaxClient, now: Date) async -> ReportOutboxCounts {
        self.client = client
        return await outbox.flush(client: client, versionsMatch: true, now: now)
    }

    /// The connection is no longer usable: sends queue until the next
    /// `connectionUsable`.
    public func connectionLost() {
        client = nil
    }

    /// Queues the report and, while the connection is usable, delivers
    /// it at once with the current client.
    public func send(_ report: ProblemReport, now: Date) async throws -> ReportSendResult {
        try await outbox.send(report, client: client, versionsMatch: client != nil, now: now)
    }
}
