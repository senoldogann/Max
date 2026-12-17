import Foundation
import os

/// Sends the answers typed on finished-run notifications (task 461), the
/// same steps on the iPhone and the Mac; each app only supplies the queue
/// of its pairing and how to reach maxd.
///
/// The answer is stored before the first send, under a message id made
/// once when the owner typed it, so a process killed mid-send keeps the
/// words and every retry is the same message: the engine's PUT replays a
/// known id and never makes a second one. Whatever does not land at once
/// earns a local notice (`NotificationReplyNotice`): waiting while it is
/// queued, not sent when maxd refuses it, when it expires or when the cap
/// pushes it out. A delivery takes the notice down. `onChange` tells the
/// open chat to show the queued answers again.
@MainActor
public final class NotificationReplySender {
    /// One post of one reply to maxd; throws what the client threw.
    public typealias Send = @MainActor (QueuedNotificationReply) async throws -> Void

    private let notices: any NotificationReplyNoticePosting
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "NotificationReplies")
    /// Guards the drain against a second one starting while the first is
    /// awaiting maxd. Two would send the same id twice, which the engine
    /// replays, but each would also post its own notices.
    private var isDraining = false
    private var heldNotices: Set<UUID> = []
    /// The replies a send is in flight for, counted because a drain and a
    /// fresh reply can hold the same entry at once. A new reply stored
    /// while one of these awaits maxd must not let the cap evict it
    /// (task 754), so `store` protects every id named here.
    private var dispatching: [UUID: Int] = [:]
    /// Called after the stored replies changed, so the open chat shows
    /// the ones still waiting, with the ids delivered by this change: the
    /// chat keeps those on screen until its reload brings the stored copy.
    /// Set by the app's root view.
    public var onChange: ((_ delivered: Set<UUID>) -> Void)?

    public init(notices: any NotificationReplyNoticePosting) {
        self.notices = notices
    }

    /// Sends one answer typed on a notification for this chat. Whitespace
    /// alone sends nothing. The entry is stored first when there is a
    /// queue; `send` is nil when no client can be made yet (the Mac before
    /// maxd's token is readable), and the entry then waits for `drain`.
    /// With no queue and no way to send, the words go back to the owner in
    /// a not-sent notice. Returns the entry, or nil for an empty answer.
    @discardableResult
    public func reply(
        conversationID: String, text: String, queue: NotificationReplyQueue?,
        now: Date = Date(), localOrigin: String? = nil,
        waitingNotice: NotificationReplyNotice.Reason = .waiting, send: Send?
    ) async -> QueuedNotificationReply? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        let entry = QueuedNotificationReply(
            conversationID: conversationID, text: trimmed, queuedAt: now, localOrigin: localOrigin
        )
        let queued = await store(entry, in: queue)
        // Single claim with the re-read (tasks 936, 959): storing
        // awaited, and a drain may have claimed, sent and removed
        // the entry meanwhile; a raw claim would send it again.
        let claim = queued ? queue?.claimWaiting(entry) : nil
        if queued, claim == nil {
            // Still waiting: another holder is dispatching it, so
            // the waiting notice is owed. Gone: that drain already
            // handled it, and a waiting notice would be a lie.
            if queue?.pending(now: now).contains(where: { $0.messageID == entry.messageID }) == true {
                await notices.post(NotificationReplyNotice(reason: waitingNotice, reply: entry))
            }
            return entry
        }
        defer { claim?.release() }
        // The open chat shows it as waiting from the first moment.
        if queued { onChange?([]) }
        guard let send else {
            if queued && waitingNotice == .needsReview { heldNotices.insert(entry.messageID) }
            await notices.post(NotificationReplyNotice(reason: queued ? waitingNotice : .notSent, reply: entry))
            return entry
        }
        switch await attempt(entry, send: send) {
        case .delivered:
            queue?.remove(messageID: entry.messageID)
            notices.remove(messageID: entry.messageID)
            if queued { onChange?([entry.messageID]) }
        case .refused:
            // Kept failed in its chat (task 930) when there is a queue.
            if queued { queue?.markFailed(messageID: entry.messageID) }
            await notices.post(NotificationReplyNotice(reason: .notSent, reply: entry))
            if queued { onChange?([]) }
        case .retryLater:
            // A drain that overlapped this send may have delivered it.
            let waits = queued && queue?.pending(now: now).contains { $0.messageID == entry.messageID } == true
            guard !queued || waits else { break }
            await notices.post(NotificationReplyNotice(reason: waits ? waitingNotice : .notSent, reply: entry))
        }
        return entry
    }

    /// Sends the queued answers oldest first, each under its own id, on a
    /// usable connection. Delivered entries leave quietly and lose their
    /// notice; refused and expired ones leave with a not-sent notice; one
    /// that still cannot reach maxd stays without a new notice (its
    /// waiting notice is up) and never blocks the others.
    public func drain(
        queue: NotificationReplyQueue, now: Date = Date(), localOrigin: String? = nil, send: Send
    ) async {
        guard !isDraining else { return }
        isDraining = true
        defer { isDraining = false }
        var changed = false
        var delivered: Set<UUID> = []
        for expired in queue.expire(now: now, protecting: Set(dispatching.keys)) {
            logger.warning("a queued reply to chat \(expired.conversationID, privacy: .public) expired unsent")
            await notices.post(NotificationReplyNotice(reason: .notSent, reply: expired))
            changed = true
        }
        // The whole snapshot is dispatching, not just the entry being
        // sent: one stored meanwhile must not evict a later entry this
        // drain is about to send from the snapshot anyway.
        let pending = queue.pending(now: now)
        heldNotices.formIntersection(pending.map(\.messageID))
        beginDispatching(pending.map(\.messageID))
        defer { endDispatching(pending.map(\.messageID)) }
        for reply in pending {
            // Single claim (task 936), re-read after it (task 955):
            // a snapshot the first sender already sent is skipped.
            guard let claim = queue.claimWaiting(reply) else { continue }
            defer { claim.release() }
            if let localOrigin, reply.localOrigin != localOrigin {
                if heldNotices.insert(reply.messageID).inserted {
                    await notices.post(NotificationReplyNotice(reason: .needsReview, reply: reply))
                }
                continue
            }
            switch await attempt(reply, send: send) {
            case .delivered:
                queue.remove(messageID: reply.messageID)
                notices.remove(messageID: reply.messageID)
                delivered.insert(reply.messageID)
                changed = true
            case .refused:
                queue.markFailed(messageID: reply.messageID)
                await notices.post(NotificationReplyNotice(reason: .notSent, reply: reply))
                changed = true
            case .retryLater:
                continue
            }
        }
        if changed { onChange?(delivered) }
    }

    /// Stores the entry and tells the owner about any answer the cap
    /// pushed out. False when there is no queue or the write failed: the
    /// send is then the only chance, and a failure becomes not-sent.
    private func store(_ entry: QueuedNotificationReply, in queue: NotificationReplyQueue?) async -> Bool {
        guard let queue else { return false }
        do {
            for dropped in try queue.enqueue(
                entry, protecting: Set(dispatching.keys).union([entry.messageID])
            ) {
                logger.warning(
                    "reply queue at cap \(NotificationReplyQueue.maxCount, privacy: .public), dropped the oldest for chat \(dropped.conversationID, privacy: .public)"
                )
                await notices.post(NotificationReplyNotice(reason: .notSent, reply: dropped))
            }
            return true
        } catch {
            logger.error(
                "a notification reply could not be stored: \(error.localizedDescription, privacy: .public)"
            )
            return false
        }
    }

    private func beginDispatching(_ ids: [UUID]) {
        for id in ids { dispatching[id, default: 0] += 1 }
    }

    private func endDispatching(_ ids: [UUID]) {
        for id in ids {
            guard let count = dispatching[id] else { continue }
            dispatching[id] = count > 1 ? count - 1 : nil
        }
    }

    private func attempt(_ reply: QueuedNotificationReply, send: Send) async -> NotificationReplySendOutcome {
        beginDispatching([reply.messageID])
        defer { endDispatching([reply.messageID]) }
        do {
            try await send(reply)
            return .delivered
        } catch {
            logger.warning(
                "sending a reply to chat \(reply.conversationID, privacy: .public) failed: \(error.localizedDescription, privacy: .public)"
            )
            return notificationReplySendOutcome(for: error)
        }
    }
}
