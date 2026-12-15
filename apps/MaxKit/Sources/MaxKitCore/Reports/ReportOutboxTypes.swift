import Foundation

/// What one attempt to submit a report found.
public enum ReportSendOutcome: Equatable, Sendable {
    /// The engine answered with this HTTP status. Status 0 is a
    /// request that could not be built at all; it fails visibly.
    case http(status: Int)
    /// The request never got an HTTP answer.
    case networkError
}

/// What the outbox does with an entry after one attempt.
public enum ReportOutboxAction: Equatable, Sendable {
    /// The engine holds the report; delete the entry.
    case deleteEntry
    /// Keep the entry and try again after a backoff.
    case retryWithBackoff
    /// Keep the entry until the device is paired again.
    case waitForRepair
    /// The engine has no report intake, or its API version does
    /// not match this app's (426): an update is needed. Keep the
    /// entry; it retries once the versions match again and never
    /// sits failed forever.
    case needsMacUpdate
    /// The engine's report store is full. Keep the entry, visible.
    case storeFull
    /// The engine refused this report. Keep the entry, visible, with
    /// the status; resending the same body cannot change the answer.
    case failed(status: Int)
}

/// The outbox decision table, as a pure function of one attempt's
/// outcome. Nothing is dropped silently: only a 2xx deletes an entry.
///
/// A status outside the table (a redirect the session did not
/// follow) retries with backoff, like a network error: the engine
/// gave no verdict on the report itself. Status 0, a request that
/// could not be built, fails visibly instead.
public func outboxAction(for outcome: ReportSendOutcome) -> ReportOutboxAction {
    switch outcome {
    case .networkError:
        return .retryWithBackoff
    case .http(let status):
        switch status {
        case 200..<300:
            return .deleteEntry
        case 401:
            return .waitForRepair
        case 404, 426:
            return .needsMacUpdate
        case 507:
            return .storeFull
        case 429, 500..<600:
            return .retryWithBackoff
        case 0, 400..<500:
            return .failed(status: status)
        default:
            return .retryWithBackoff
        }
    }
}

/// How long the outbox waits before retry attempt `attempt` (the
/// first retry is attempt 1): 30 seconds, doubling, capped at an hour.
public func reportRetryDelay(attempt: Int) -> Duration {
    let exponent = min(max(attempt - 1, 0), 7)
    return .seconds(min(30 * (1 << exponent), 3600))
}

/// Where one queued report stands, for Settings to show. The waiting
/// states are still to deliver; `failed` and `unreadable` need the
/// owner's eye, and `storeFull` is visible while it waits.
public enum ReportOutboxEntryState: Equatable, Sendable {
    case waiting
    case waitingForRepair
    case needsMacUpdate
    case storeFull
    case failed(status: Int)
    /// The entry's file does not decode. It is kept, never deleted.
    case unreadable
}

/// One queued report as Settings lists it. `createdAt` is nil only for
/// an entry whose file does not decode.
public struct ReportOutboxEntrySummary: Equatable, Sendable {
    public let id: UUID
    public let createdAt: Date?
    public let state: ReportOutboxEntryState

    public init(id: UUID, createdAt: Date?, state: ReportOutboxEntryState) {
        self.id = id
        self.createdAt = createdAt
        self.state = state
    }
}

/// The counts Settings shows: reports still to deliver, and reports
/// that failed or cannot be read.
public struct ReportOutboxCounts: Equatable, Sendable {
    public let waiting: Int
    public let failed: Int

    public init(waiting: Int, failed: Int) {
        self.waiting = waiting
        self.failed = failed
    }
}

/// What sending one report did.
public enum ReportSendResult: Equatable, Sendable {
    /// The engine holds the report and the entry is deleted.
    case delivered
    /// The report is on disk in this state, to be flushed later.
    case queued(ReportOutboxEntryState)
}

extension ReportOutboxEntryState: Codable {
    private enum CodingKeys: String, CodingKey {
        case kind, status
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .waiting:
            try container.encode("waiting", forKey: .kind)
        case .waitingForRepair:
            try container.encode("waiting_for_repair", forKey: .kind)
        case .needsMacUpdate:
            try container.encode("needs_mac_update", forKey: .kind)
        case .storeFull:
            try container.encode("store_full", forKey: .kind)
        case .failed(let status):
            try container.encode("failed", forKey: .kind)
            try container.encode(status, forKey: .status)
        case .unreadable:
            try container.encode("unreadable", forKey: .kind)
        }
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        switch try container.decode(String.self, forKey: .kind) {
        case "waiting":
            self = .waiting
        case "waiting_for_repair":
            self = .waitingForRepair
        case "needs_mac_update":
            self = .needsMacUpdate
        case "store_full":
            self = .storeFull
        case "failed":
            self = .failed(status: try container.decode(Int.self, forKey: .status))
        case "unreadable":
            self = .unreadable
        default:
            throw DecodingError.dataCorruptedError(
                forKey: .kind, in: container,
                debugDescription: "unknown report outbox entry state"
            )
        }
    }
}

extension Duration {
    package var timeInterval: TimeInterval {
        Double(components.seconds) + Double(components.attoseconds) / 1e18
    }
}
