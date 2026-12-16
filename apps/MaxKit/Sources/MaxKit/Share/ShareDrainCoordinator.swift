import Foundation
import MaxKitShare
import Observation

/// One share maxd refused, for the "Could not share" row: what it
/// was, and the coded reason the row localizes (task 444).
public struct RefusedShare: Identifiable, Equatable, Sendable {
    public let id: UUID
    /// The first file's name, the link, or the shared words' start.
    public let summary: String
    public let refusal: ShareRefusal
}

/// What the row calls a refused share: its first file, else its
/// first link, else the start of its words.
func shareSummary(_ payload: SharePayload) -> String {
    if let file = payload.files.first {
        return payload.files.count > 1
            ? "\(file.name) +\(payload.files.count - 1)" : file.name
    }
    if let url = payload.urls.first { return url }
    let words = payload.messageText
    return words.count > 80 ? String(words.prefix(80)) + "…" : words
}

/// Owns the app's one share drain (task 444). The app creates one
/// coordinator, binds it to each usable client with the open chat,
/// and calls `drain()` on launch, on return to the foreground and
/// when a chat opens. The coordinator serializes those triggers,
/// so rebinding to a fresh client never runs two drains over the
/// inbox at once. Without a binding (offline, unpaired, no App
/// Group) draining does nothing; the shares wait in the inbox.
@MainActor
@Observable
public final class ShareDrainCoordinator {
    /// Bumped after a drain that sent at least one share, so the
    /// root reloads its chat list and refreshes the open chat.
    public private(set) var sentRevision = 0
    /// Refused shares, oldest first, as the row shows them. Read
    /// from the inbox, so they survive a relaunch and show even
    /// while no client is bound.
    public private(set) var refused: [RefusedShare] = []
    /// Whether a usable client is bound, so Try again can work.
    public var canRetry: Bool { drain != nil }

    private let inbox: ShareInbox?
    private var drain: ShareDrain?
    @ObservationIgnored private var flight: Task<Void, Never>?

    public init(inbox: ShareInbox? = ShareInbox.inAppGroup()) {
        self.inbox = inbox
        refreshRefused()
    }

    /// Binds the drain to a usable client; `currentChat` reads the
    /// open conversation at drain time, nil when none is open.
    public func bind(client: MaxClient, currentChat: @escaping @MainActor @Sendable () -> String?) {
        bind(calls: .live(client), currentChat: currentChat)
    }

    func bind(calls: ShareDrainCalls, currentChat: @escaping @MainActor @Sendable () -> String?) {
        guard let inbox else { return }
        drain = ShareDrain(inbox: inbox, calls: calls,
                           currentConversationID: { await currentChat() })
    }

    /// Drops the client when the connection is lost, so a drain
    /// trigger while offline sends nothing into a dead client.
    public func unbind() {
        drain = nil
        refreshRefused()
    }

    /// Tries a retryable refusal again: the refusal clears and the
    /// drain replays the same ids, so a share maxd already holds
    /// is never duplicated. A refusal that cannot pass, or no
    /// bound client, leaves the row as it is.
    public func retry(_ id: UUID) async {
        await waitForIdle()
        guard drain != nil, let inbox,
            let payload = inbox.pending().first(where: { $0.id == id }),
            var state = (try? inbox.drainState(for: payload)) ?? nil,
            state.refusal?.retryable == true
        else { return }
        state.refusal = nil
        guard (try? inbox.saveDrainState(state, for: payload)) != nil else { return }
        refreshRefused()
        await drain()
    }

    /// Drops a refused share and its files, at the owner's word.
    /// Waits out a running drain first and re-checks the refusal,
    /// so it never deletes a share the drain is sending.
    public func dismiss(_ id: UUID) async {
        await waitForIdle()
        guard let inbox,
            let payload = inbox.pending().first(where: { $0.id == id }),
            ((try? inbox.drainState(for: payload)) ?? nil)?.refusal != nil
        else { return }
        inbox.remove(payload)
        refreshRefused()
    }

    /// Waits for the running drain, if any. The caller then
    /// mutates synchronously on the main actor, so no new drain
    /// can start between the wait and the mutation.
    private func waitForIdle() async {
        while let flight { await flight.value }
    }

    /// Re-reads the refused shares from the inbox. A drain state
    /// that does not decode is the drain's blocked case, not a row.
    public func refreshRefused() {
        guard let inbox else {
            refused = []
            return
        }
        refused = inbox.pending().compactMap { payload in
            guard let state = (try? inbox.drainState(for: payload)) ?? nil,
                state.matches(payload), let refusal = state.refusal
            else { return nil }
            return RefusedShare(id: payload.id, summary: shareSummary(payload),
                                refusal: refusal)
        }
    }

    /// Drains the inbox once; a call during a drain waits for it,
    /// then drains again, so a share kept meanwhile is not missed.
    public func drain() async {
        if let flight {
            await flight.value
            return await drain()
        }
        let flight = Task { await self.runDrain() }
        self.flight = flight
        await flight.value
    }

    private func runDrain() async {
        defer { flight = nil }
        guard let drain else {
            refreshRefused()
            return
        }
        let report = await drain.drain()
        if !report.sent.isEmpty { sentRevision += 1 }
        refreshRefused()
    }
}
