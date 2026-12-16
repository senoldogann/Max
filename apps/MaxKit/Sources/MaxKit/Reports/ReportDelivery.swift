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
/// lost sends nothing. The outbox's scheduled retry reads it the same
/// way, through the box this delivery keeps current, so a retry that
/// fires after the connection was lost sends nothing either.
@MainActor
public final class ReportDelivery {
    private let outbox: ReportOutbox
    /// The client of the usable connection, or nil while there is none.
    private var client: MaxClient?

    public init(outbox: ReportOutbox) {
        self.outbox = outbox
        outbox.retryClientBox.register()
    }

    /// The connection became usable with this client: sends and flushes
    /// use it from now on.
    public func connectionUsable(client: MaxClient) {
        self.client = client
        outbox.retryClientBox.set(client)
    }

    /// The connection is no longer usable: sends queue, and a flush
    /// sends nothing, until the next `connectionUsable`.
    public func connectionLost() {
        client = nil
        outbox.retryClientBox.set(nil)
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

extension ReportOutbox {
    /// The client a scheduled retry fires with. While a
    /// `ReportDelivery` owns the connection, it is the usable
    /// connection's client as it stands at firing, or nil once the
    /// connection is lost; the captured client of the pass that
    /// scheduled the retry is never kept. Without a delivery (the
    /// outbox flushed on its own), the captured client stands, as
    /// there is no connection to lose.
    func retryClient(captured: MaxClient) -> MaxClient? {
        let snapshot = retryClientBox.snapshot()
        return snapshot.managed ? snapshot.client : captured
    }
}

/// The usable connection's client, shared between `ReportDelivery`,
/// which owns the connection on the main actor, and the outbox's
/// scheduled retry, which must not keep a lost connection's client.
/// The delivery registers once and then updates the client
/// synchronously as the connection becomes usable and is lost, so
/// the retry reads the connection as it stands when it fires.
final class ReportRetryClientBox: @unchecked Sendable {
    private let lock = NSLock()
    private var managed = false
    private var client: MaxClient?

    func register() {
        lock.withLock { managed = true }
    }

    func set(_ client: MaxClient?) {
        lock.withLock { self.client = client }
    }

    func snapshot() -> (managed: Bool, client: MaxClient?) {
        lock.withLock { (managed, client) }
    }
}
