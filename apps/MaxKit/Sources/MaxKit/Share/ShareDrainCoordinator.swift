import Foundation
import MaxKitShare
import Observation

/// One share the "Could not share" row lists (tasks 444, 673):
/// what it was, and why it cannot send. A nil refusal is a
/// blocked share — its saved drain state is corrupt or no longer
/// matches the payload, so sending could duplicate it and only
/// Dismiss is offered.
public struct ShareProblem: Identifiable, Equatable, Sendable {
    public let id: UUID
    /// The first file's name, the link, or the shared words' start.
    public let summary: String
    /// Why maxd refused it, coded for the row to localize.
    public let refusal: ShareRefusal?
}

/// What the row calls a share: its first file, else its first
/// link, else the start of its words.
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
/// Unpairing and the owner erase clear the inbox through
/// `clearInbox()` (task 673).
@MainActor
@Observable
public final class ShareDrainCoordinator {
    /// Bumped after a drain that sent at least one share, so the
    /// root reloads its chat list and refreshes the open chat.
    public private(set) var sentRevision = 0
    /// Refused and blocked shares, oldest first, as the row shows
    /// them. Read from the inbox, so they survive a relaunch and
    /// show even while no client is bound.
    public private(set) var problems: [ShareProblem] = []
    /// Whether a usable client is bound, so Try again can work.
    public var canRetry: Bool { drain != nil }

    private let inbox: ShareInbox?
    private var drain: ShareDrain?
    @ObservationIgnored private var flight: Task<Void, Never>?
    @ObservationIgnored private var clearFlight: Task<Void, Never>?

    public init(inbox: ShareInbox? = ShareInbox.inAppGroup()) {
        self.inbox = inbox
        refreshProblems()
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
        refreshProblems()
    }

    /// Unpairing and the owner erase (task 673): stops the bound
    /// drain before its next upload or send, waits it out, then
    /// drops every kept share, so one pairing's refused summaries
    /// and files never show to, or send to, the next. A second
    /// call while one clear runs — the Mac's Settings and its
    /// window both report one erase — waits for that clear
    /// instead of clearing again over a fresh binding, and a
    /// drain trigger during the clear waits for it too.
    public func clearInbox() async {
        if let clearFlight {
            await clearFlight.value
            return
        }
        let flight = Task { await self.runClear() }
        clearFlight = flight
        await flight.value
    }

    private func runClear() async {
        drain?.cancel()
        drain = nil
        await waitForIdle()
        inbox?.clear()
        problems = []
        clearFlight = nil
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
        refreshProblems()
        await drain()
    }

    /// Drops a refused or blocked share and its files, at the
    /// owner's word. Waits out a running drain first and
    /// re-checks the problem, so it never deletes a share the
    /// drain is sending.
    public func dismiss(_ id: UUID) async {
        await waitForIdle()
        guard let inbox,
            let payload = inbox.pending().first(where: { $0.id == id }),
            problem(for: payload) != nil
        else { return }
        inbox.remove(payload)
        refreshProblems()
    }

    /// Waits for the running drain, if any. The caller then
    /// mutates synchronously on the main actor, so no new drain
    /// can start between the wait and the mutation.
    private func waitForIdle() async {
        while let flight { await flight.value }
    }

    /// Re-reads the refused and blocked shares from the inbox.
    public func refreshProblems() {
        guard let inbox else {
            problems = []
            return
        }
        problems = inbox.pending().compactMap { problem(for: $0) }
    }

    /// The row's entry for one payload, or nil while it may still
    /// send: a refusal maxd recorded, or blocked when the saved
    /// state does not decode or no longer matches the payload —
    /// the drain's own blocked case, with Dismiss as the only way
    /// out.
    private func problem(for payload: SharePayload) -> ShareProblem? {
        guard let inbox else { return nil }
        let state: ShareDrainState?
        do {
            state = try inbox.drainState(for: payload)
        } catch {
            return ShareProblem(id: payload.id, summary: shareSummary(payload),
                                refusal: nil)
        }
        guard let state else { return nil }
        guard state.matches(payload), !state.conversationID.isEmpty else {
            return ShareProblem(id: payload.id, summary: shareSummary(payload),
                                refusal: nil)
        }
        guard let refusal = state.refusal else { return nil }
        return ShareProblem(id: payload.id, summary: shareSummary(payload),
                            refusal: refusal)
    }

    /// Drains the inbox once; a call during a drain waits for it,
    /// then drains again, so a share kept meanwhile is not missed.
    /// A call during an unpair/erase clear waits for the clear,
    /// so it never sends the old pairing's shares.
    public func drain() async {
        if let clearFlight {
            await clearFlight.value
            return await drain()
        }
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
            refreshProblems()
            return
        }
        let report = await drain.drain()
        if !report.sent.isEmpty { sentRevision += 1 }
        refreshProblems()
    }
}
