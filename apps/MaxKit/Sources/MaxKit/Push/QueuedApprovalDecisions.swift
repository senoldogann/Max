import Foundation
import os

private let queueLogger = Logger(subsystem: "dev.senoldogan.max", category: "ApprovalQueue")

/// One Allow or Deny tapped on a notification that could not be sent yet:
/// the Mac was unreachable, this build was refused with a 426, or no
/// paired connection could be made. It is kept until a later connection
/// delivers it or maxd refuses it, so the answer survives the process
/// iOS launched in the background to hear the tap (tasks 505 and 509).
/// The same queue and rules serve the Mac's banners: an answer clicked
/// while maxd is down or outdated is kept the same way.
public struct QueuedApprovalDecision: Codable, Equatable, Sendable {
    public let approvalID: String
    public let allow: Bool
    /// When the owner tapped, for expiry: an approval lives 600 s, so an
    /// entry older than that plus a margin answers nothing and is dropped.
    public let queuedAt: Date
    /// What the approval asks, as the notification named it, so a queued
    /// allow's later proof prompt can say what it approves. Nil when the
    /// notification carried no summary.
    public let summary: String?
    public let localOrigin: String?

    public init(
        approvalID: String, allow: Bool, queuedAt: Date = Date(), summary: String? = nil,
        localOrigin: String? = nil
    ) {
        self.approvalID = approvalID
        self.allow = allow
        self.queuedAt = queuedAt
        self.summary = summary
        self.localOrigin = localOrigin
    }

    private enum CodingKeys: String, CodingKey {
        case approvalID, allow, queuedAt, summary, localOrigin
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        approvalID = try container.decode(String.self, forKey: .approvalID)
        allow = try container.decode(Bool.self, forKey: .allow)
        // Entries queued before expiry existed have no date: they are
        // older than any approval, so they read as long expired and drop.
        queuedAt = try container.decodeIfPresent(Date.self, forKey: .queuedAt) ?? .distantPast
        summary = try container.decodeIfPresent(String.self, forKey: .summary)
        localOrigin = try container.decodeIfPresent(String.self, forKey: .localOrigin)
    }
}

/// What one attempt to send a queued decision means for the queue.
public enum ApprovalDecisionSendOutcome: Equatable, Sendable {
    /// maxd took the decision: the entry leaves the queue.
    case delivered
    /// maxd answered and refused it, as for an approval already decided
    /// (409), an allow this device may not give (403), or any other
    /// answer that is not an unreachable Mac or a 426: the entry leaves
    /// the queue, because sending it again cannot change that.
    case refused
    /// The decision could not reach maxd, or this build must update
    /// first (426): the entry stays for the next connection. These are
    /// the only failures that queue.
    case retryLater
}

/// The queue outcome one send failure means, as a pure function of the
/// error. Only "could not reach maxd" (a lost connection, the tailnet
/// unreachable, a 502/504 gateway answer) and a 426 update screen keep
/// the entry; every other failure — a refusal, a 409 for an approval
/// already decided, a 5xx from a maxd that did answer, an undecodable
/// answer, anything unrecognised — drops it, so the queue never retries
/// against a possibly decided approval. A device-proof failure is not
/// classified here: it needs the owner in the foreground, so the caller
/// never queues it.
public func approvalDecisionSendOutcome(for error: Error) -> ApprovalDecisionSendOutcome {
    if isConnectionError(error) { return .retryLater }
    guard let clientError = error as? MaxClientError else { return .refused }
    switch clientError {
    case .updateNeeded:
        return .retryLater
    case .http(let statusCode, _):
        return statusCode == 426 ? .retryLater : .refused
    case .tailnetUnreachable:
        return .retryLater
    case .policy, .invalidResponse, .invalidURL, .decodingFailed, .streamEndedEarly, .deviceTokenRejected:
        return .refused
    }
}

/// The queued notification decisions, kept as JSON in `UserDefaults` so
/// they survive the process, on the iPhone and the Mac alike. One entry
/// per approval: a newer tap on the same approval replaces the older
/// answer in place, so the owner's last word is the one sent, once.
/// Entries leave when a send delivers or refuses them, when they expire
/// (the approval's 600 s lifetime plus a margin), or when the cap pushes
/// the oldest out; a crash mid-send leaves the entry, and the retry of a
/// decision that did land is refused and dropped. One entry that still
/// cannot reach maxd never blocks the others behind it.
public struct ApprovalDecisionQueue {
    /// The `UserDefaults` key holding the queue JSON.
    public static let defaultsKey = "queuedApprovalDecisions"
    /// How long an entry may wait: the approval lifetime (600 s) plus a
    /// margin for clock and reconnect slack.
    public static let maxAge: TimeInterval = 900
    /// The most entries kept; a newer tap pushes the oldest out.
    public static let maxCount = 20

    /// Queue metadata, not part of the public decision. Keep the same
    /// flat JSON so previous builds can still read it. Entries from
    /// before task 788 have no revision; every enqueue gets a fresh one,
    /// even if the tap and timestamp are identical after a clear.
    private struct Entry: Codable, Equatable {
        let decision: QueuedApprovalDecision
        let revision: UUID?

        private enum CodingKeys: String, CodingKey { case revision }

        init(_ decision: QueuedApprovalDecision) {
            self.decision = decision
            revision = UUID()
        }

        init(from decoder: Decoder) throws {
            decision = try QueuedApprovalDecision(from: decoder)
            let keys = try decoder.container(keyedBy: CodingKeys.self)
            revision = try keys.decodeIfPresent(UUID.self, forKey: .revision)
        }

        func encode(to encoder: Encoder) throws {
            try decision.encode(to: encoder)
            var keys = encoder.container(keyedBy: CodingKeys.self)
            try keys.encodeIfPresent(revision, forKey: .revision)
        }
    }

    private let defaults: UserDefaults

    public init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    /// The queued decisions, oldest first, expired ones left out.
    /// Unreadable stored data is logged and cleared rather than trapping
    /// every later launch or silently swallowing the answers it held.
    public func pending(now: Date = Date()) -> [QueuedApprovalDecision] {
        stored().map(\.decision).filter { !Self.isExpired($0, now: now) }
    }

    /// Whether an entry is too old to answer a still-pending approval.
    public static func isExpired(_ decision: QueuedApprovalDecision, now: Date) -> Bool {
        now.timeIntervalSince(decision.queuedAt) > maxAge
    }

    /// Queues a decision, replacing any older answer for the same
    /// approval in its place and, past the cap, pushing the oldest out.
    /// Expired entries stay stored until `flush` drops and reports them,
    /// so their failure notices come down too. Returns the approval ids
    /// pushed out by the cap, so the caller can take their notices down.
    @discardableResult
    public func enqueue(
        _ decision: QueuedApprovalDecision, now: Date = Date()
    ) -> [String] {
        var queued = stored()
        if let index = queued.firstIndex(where: { $0.decision.approvalID == decision.approvalID }) {
            queued[index] = Entry(decision)
        } else {
            queued.append(Entry(decision))
        }
        var dropped: [String] = []
        while queued.count > Self.maxCount {
            dropped.append(queued.removeFirst().decision.approvalID)
        }
        if !dropped.isEmpty {
            queueLogger.warning(
                "approval queue at cap \(Self.maxCount, privacy: .public), dropped oldest: \(dropped.joined(separator: ","), privacy: .public)"
            )
        }
        save(queued)
        return dropped
    }

    /// Takes one approval's entry out, once it is delivered or refused,
    /// or the owner decided it in the app instead.
    public func remove(approvalID: String) {
        save(stored().filter { $0.decision.approvalID != approvalID })
    }

    /// Empties the queue, as when this device unpairs or re-pairs and its
    /// answers must not go out through a later pairing.
    public func clear() {
        defaults.removeObject(forKey: Self.defaultsKey)
    }

    /// Sends the queued decisions oldest first through `send`, taking
    /// each delivered or refused entry out as it goes. An entry that
    /// still cannot reach maxd stays queued and the pass moves on to
    /// the next, so one stuck answer never blocks the others. Expired
    /// entries are dropped unsent and their ids returned, so the caller
    /// can take their failure notices down. The caller guards against
    /// two flushes running at once. It runs on the caller's actor
    /// (`nonisolated(nonsending)`), so `send` and the queue never cross
    /// an isolation boundary.
    nonisolated(nonsending) public func flush(
        now: Date = Date(),
        send: (QueuedApprovalDecision) async -> ApprovalDecisionSendOutcome
    ) async -> [String] {
        let all = stored()
        let expired = all.map(\.decision).filter { Self.isExpired($0, now: now) }
        let snapshot = all.filter { !Self.isExpired($0.decision, now: now) }
        if !expired.isEmpty {
            queueLogger.warning(
                "dropping \(expired.count, privacy: .public) expired queued approval decisions: \(expired.map(\.approvalID).joined(separator: ","), privacy: .public)"
            )
            save(snapshot)
        }
        // Each await lets a tap replace this entry or a later one.
        // Never send a withdrawn revision, or retire its replacement.
        // New work belongs to the next connection, not this snapshot.
        for entry in snapshot {
            guard stored().contains(entry) else { continue }
            switch await send(entry.decision) {
            case .delivered, .refused:
                var current = stored()
                guard let index = current.firstIndex(of: entry) else { continue }
                current.remove(at: index)
                save(current)
            case .retryLater:
                continue
            }
        }
        return expired.map(\.approvalID)
    }

    private func stored() -> [Entry] {
        guard let data = defaults.data(forKey: Self.defaultsKey) else { return [] }
        do {
            return try JSONDecoder().decode([Entry].self, from: data)
        } catch {
            queueLogger.error(
                "queued approval decisions unreadable, clearing them: \(error.localizedDescription, privacy: .public)"
            )
            defaults.removeObject(forKey: Self.defaultsKey)
            return []
        }
    }

    private func save(_ queued: [Entry]) {
        do {
            defaults.set(try JSONEncoder().encode(queued), forKey: Self.defaultsKey)
        } catch {
            queueLogger.error(
                "queued approval decisions could not be saved: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}

/// Takes one approval's queued notification answer out of the standard
/// queue: the owner decided it in the app, so the queued tap must not
/// send a second, possibly opposite, answer later.
public func removeQueuedApprovalDecision(approvalID: String) {
    ApprovalDecisionQueue(defaults: .standard).remove(approvalID: approvalID)
}
