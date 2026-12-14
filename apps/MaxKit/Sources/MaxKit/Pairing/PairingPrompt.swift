import Foundation

/// A pending request, not the database row number alone.
public struct PairingRequestIdentity: Hashable, Sendable {
    public let id: Int
    public let createdAt: String
}

extension PendingDevice {
    public var requestIdentity: PairingRequestIdentity {
        PairingRequestIdentity(id: id, createdAt: createdAt)
    }
}

/// What the Mac's pairing prompt is doing: the device it is asking about,
/// the devices waiting behind it, and the unexpired requests it has already taken in.
///
/// A device is asked about once. It leaves the prompt when the owner
/// answers it (`advancePairingPrompt`) or when it drops out of maxd's
/// pending list, because its deadline passed or another session decided it
/// (`applyPendingPairings`). The prompt never blocks polling, so a device
/// that lapses while its question is on screen is noticed on the next poll.
public struct PairingPromptState: Equatable, Sendable {
    public var asking: PendingDevice?
    public var queue: [PendingDevice]
    public var seen: [PairingRequestIdentity: Date]

    public init(asking: PendingDevice?, queue: [PendingDevice], seen: [PairingRequestIdentity: Date]) {
        self.asking = asking
        self.queue = queue
        self.seen = seen
    }

    /// Nothing asked, nothing waiting, nothing seen.
    public static let empty = PairingPromptState(asking: nil, queue: [], seen: [:])
}

/// The prompt after one poll, and the devices that left maxd's pending list
/// before the owner answered them, so the app can say they lapsed.
public struct PairingPromptUpdate: Equatable, Sendable {
    public var state: PairingPromptState
    public var lapsed: [PendingDevice]

    public init(state: PairingPromptState, lapsed: [PendingDevice]) {
        self.state = state
        self.lapsed = lapsed
    }
}

/// Folds one poll of `GET /v1/pairing/pending` into the prompt.
///
/// Devices no longer pending are dropped and reported as lapsed: the one
/// on screen first, then queued ones in queue order. New ids join the queue
/// in maxd's order, once each, even when a poll repeats an id. When nothing
/// is on screen, the first queued device is asked about next.
public func applyPendingPairings(
    _ state: PairingPromptState, pending: [PendingDevice], now: Date = .now
) -> PairingPromptUpdate {
    let active = pending.filter { $0.expiresAt > now }
    let byRequest = Dictionary(active.map { ($0.requestIdentity, $0) }, uniquingKeysWith: { first, _ in first })
    let pendingIDs = Set(byRequest.keys)
    var lapsed: [PendingDevice] = []
    var asking = state.asking
    if let current = asking {
        asking = byRequest[current.requestIdentity]
        if asking == nil { lapsed.append(current) }
    }
    lapsed.append(contentsOf: state.queue.filter { !pendingIDs.contains($0.requestIdentity) })
    var queue = state.queue.compactMap { byRequest[$0.requestIdentity] }
    // Retain a lapsed request until its original deadline, in case a
    // delayed poll repeats it. A different creation time remains distinct.
    var seen = state.seen.filter { pendingIDs.contains($0.key) || $0.value > now }
    for device in active where seen[device.requestIdentity] == nil {
        seen[device.requestIdentity] = device.expiresAt
        queue.append(device)
    }
    if asking == nil, !queue.isEmpty {
        asking = queue.removeFirst()
    }
    return PairingPromptUpdate(
        state: PairingPromptState(asking: asking, queue: queue, seen: seen),
        lapsed: lapsed
    )
}

/// The prompt after the device on screen was settled, whether answered or
/// found lapsed: the next queued device, if any, is asked about.
public func advancePairingPrompt(_ state: PairingPromptState) -> PairingPromptState {
    var queue = state.queue
    let next = queue.isEmpty ? nil : queue.removeFirst()
    return PairingPromptState(asking: next, queue: queue, seen: state.seen)
}

/// Whether a failed decision means the device is no longer pending on
/// maxd: its deadline passed, or it was already decided. maxd answers 404
/// for both; any other failure leaves the device pending, so the owner can
/// answer again.
public func isPairingNoLongerPending(_ error: Error) -> Bool {
    if case .http(let statusCode, _) = error as? MaxClientError {
        return statusCode == 404
    }
    return false
}

/// The actions a read may authorize for a pairing prompt.
public enum PairingAnswerRead: Equatable, Sendable {
    case send
    case lapsed
    case drop
}

/// Recheck the exact visible request. An older response cannot authorize
/// a decision or contradict a newer poll that still shows the request.
public func pairingAnswerAfterRead(
    displayed: PendingDevice, current: PendingDevice?, pending: [PendingDevice],
    fresh: Bool, sameIdentity: Bool, now: Date
) -> PairingAnswerRead {
    guard sameIdentity else { return .drop }
    guard displayed.expiresAt > now, let current else { return .lapsed }
    guard current == displayed, fresh else { return .drop }
    let matching = pending.filter { $0.requestIdentity == displayed.requestIdentity }
    guard !matching.isEmpty else { return .lapsed }
    return matching == [displayed] ? .send : .drop
}

/// The prompt after maxd settled one device, by the owner's answer or by
/// reporting it already gone. Only that id leaves: when it is on screen
/// the next queued device is asked; when a poll already moved on while the
/// answer was in flight, the device now on screen stays where it is.
public func settlePairingPrompt(_ state: PairingPromptState, request: PairingRequestIdentity) -> PairingPromptState {
    if state.asking?.requestIdentity == request {
        return advancePairingPrompt(state)
    }
    return PairingPromptState(
        asking: state.asking,
        queue: state.queue.filter { $0.requestIdentity != request },
        seen: state.seen
    )
}

/// The device an answer may go to: the one on screen, and only when it is
/// the device the owner answered. Nil when the screen moved on to another
/// device before the answer was handled, so a click never lands on a device
/// the owner did not see.
public func pairingAnswerTarget(_ state: PairingPromptState, request: PairingRequestIdentity) -> PendingDevice? {
    guard let asking = state.asking, asking.requestIdentity == request else { return nil }
    return asking
}
