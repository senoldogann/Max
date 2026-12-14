import Foundation

/// One Allow or Deny tapped on a notification that could not be sent yet:
/// the Mac was unreachable, this build was refused with a 426, or no
/// paired connection could be made. It is kept until a later connection
/// delivers it or maxd refuses it, so the answer survives the process
/// iOS launched in the background to hear the tap (tasks 505 and 509).
public struct QueuedApprovalDecision: Codable, Equatable, Sendable {
    public let approvalID: String
    public let allow: Bool

    public init(approvalID: String, allow: Bool) {
        self.approvalID = approvalID
        self.allow = allow
    }
}

/// What one attempt to send a queued decision means for the queue.
public enum ApprovalDecisionSendOutcome: Equatable, Sendable {
    /// maxd took the decision: the entry leaves the queue.
    case delivered
    /// maxd answered and refused it, as for an approval already decided
    /// (409) or an allow this device may not give (403): the entry
    /// leaves the queue, because sending it again cannot change that.
    case refused
    /// The decision did not reach a maxd that could answer, as when the
    /// Mac is unreachable or this build must update first (426): the
    /// entry stays for the next connection.
    case retryLater
}

/// The queue outcome one send failure means, as a pure function of the
/// error. A lost connection and a 426 keep the entry; an HTTP answer
/// below 500 refuses it; a 5xx, an undecodable answer and anything
/// unrecognised keep it, because the decision may not have landed and
/// a retry of one that did is refused with a 409 and dropped then.
/// A device-proof failure is not classified here: it needs the owner in
/// the foreground, so the caller never queues it.
public func approvalDecisionSendOutcome(for error: Error) -> ApprovalDecisionSendOutcome {
    if isConnectionError(error) { return .retryLater }
    guard let clientError = error as? MaxClientError else { return .retryLater }
    switch clientError {
    case .updateNeeded, .tailnetUnreachable:
        return .retryLater
    case .http(let statusCode, _):
        return statusCode >= 500 ? .retryLater : .refused
    case .policy:
        return .refused
    case .invalidResponse, .invalidURL, .decodingFailed, .streamEndedEarly:
        return .retryLater
    }
}

/// The queued notification decisions, kept as JSON in `UserDefaults` so
/// they survive the process. One entry per approval: a newer tap on the
/// same approval replaces the older answer in place, so the owner's
/// last word is the one sent, once. Entries leave only when a send
/// delivers or refuses them; a crash mid-send leaves the entry, and
/// the retry of a decision that did land is refused and dropped.
public struct ApprovalDecisionQueue {
    /// The `UserDefaults` key holding the queue JSON.
    public static let defaultsKey = "queuedApprovalDecisions"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    /// The queued decisions, oldest first. Unreadable stored data reads
    /// as an empty queue rather than trapping every later launch.
    public func pending() -> [QueuedApprovalDecision] {
        guard let data = defaults.data(forKey: Self.defaultsKey),
            let queued = try? JSONDecoder().decode([QueuedApprovalDecision].self, from: data)
        else { return [] }
        return queued
    }

    /// Queues a decision, replacing any older answer for the same
    /// approval in its place.
    public func enqueue(_ decision: QueuedApprovalDecision) {
        var queued = pending()
        if let index = queued.firstIndex(where: { $0.approvalID == decision.approvalID }) {
            queued[index] = decision
        } else {
            queued.append(decision)
        }
        save(queued)
    }

    /// Takes one approval's entry out, once it is delivered or refused.
    public func remove(approvalID: String) {
        save(pending().filter { $0.approvalID != approvalID })
    }

    /// Empties the queue, as when this iPhone unpairs and its answers
    /// must not go out through a later pairing.
    public func clear() {
        defaults.removeObject(forKey: Self.defaultsKey)
    }

    /// Sends the queued decisions oldest first through `send`, taking
    /// each delivered or refused entry out as it goes. The first
    /// `retryLater` stops the pass with that entry and the rest still
    /// queued, so an unreachable Mac is asked once, not once per entry.
    /// The caller guards against two flushes running at once. It runs on
    /// the caller's actor (`nonisolated(nonsending)`), so `send` and the
    /// queue never cross an isolation boundary.
    nonisolated(nonsending) public func flush(
        send: (QueuedApprovalDecision) async -> ApprovalDecisionSendOutcome
    ) async {
        for decision in pending() {
            switch await send(decision) {
            case .delivered, .refused:
                remove(approvalID: decision.approvalID)
            case .retryLater:
                return
            }
        }
    }

    private func save(_ queued: [QueuedApprovalDecision]) {
        guard let data = try? JSONEncoder().encode(queued) else { return }
        defaults.set(data, forKey: Self.defaultsKey)
    }
}
