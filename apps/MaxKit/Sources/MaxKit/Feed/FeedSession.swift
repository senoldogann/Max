import Foundation
import Observation

/// Whether the prompt card's Generate can run: a non-blank draft, and
/// no save or generation already in flight. Pure.
public func feedCanGenerate(draft: String, isSaving: Bool, isGenerating: Bool) -> Bool {
    !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        && !isSaving && !isGenerating
}

/// The Feed screen's finished scheduled work: it loads on appear, and
/// again when the owner pulls to refresh. It also carries the prompt
/// card (task 659): the stored prompt, its draft and Generate, shown
/// only when the engine lists `feed_generate`.
///
/// A thin adapter over `MaxClient`: the row words are the pure
/// `feedRowModel` function.
@MainActor
@Observable
public final class FeedSession {
    /// The rows, newest first.
    public private(set) var items: [FeedItem] = []
    /// True while a fetch is in flight.
    public private(set) var isLoading = false
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// True once a fetch has succeeded, so the screen can tell an
    /// empty feed from an unloaded one. Derived from `loadedAt`, so
    /// the two never disagree.
    public var hasLoaded: Bool { loadedAt != nil }

    /// True once the engine has listed `feed_generate` and answered
    /// the prompt read, so the screens show the prompt card. An older
    /// engine leaves it false and no card shows.
    public private(set) var promptAvailable = false
    /// The prompt as the owner is editing it.
    public var promptDraft = ""
    /// True while a prompt save is in flight.
    public private(set) var isSavingPrompt = false
    /// True after Generate started a run, until the next load: the
    /// finished post then tops the feed, and a second Generate while
    /// it still runs is the engine's 409 to refuse.
    public private(set) var isGenerating = false
    /// Why the last prompt save or generate failed, or nil.
    public private(set) var promptFailure: String?
    /// The prompt as last read from or written to the engine.
    @ObservationIgnored private var savedPrompt: String?
    /// The version answer the prompt calls guard on, read with the
    /// prompt; nil until then.
    @ObservationIgnored private var engine: VersionOut?

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?

    private let client: MaxClient
    private let limit: Int
    /// The feed's pictures, loaded and decoded through the same media
    /// store and cache as chat cards (task 909).
    public let cardImages: CardImageLoader

    public init(client: MaxClient, limit: Int) {
        self.client = client
        self.limit = limit
        self.cardImages = CardImageLoader(client: client)
    }

    /// Whether the draft differs from the stored prompt.
    public var promptIsDirty: Bool {
        promptDraft.trimmingCharacters(in: .whitespacesAndNewlines) != (savedPrompt ?? "")
    }

    /// Fetches the newest rows and, where the engine has it, the
    /// stored prompt. A failure keeps the rows already shown and sets
    /// `failure`; a prompt read that fails only hides the card. A
    /// second load while one is running is ignored. An edited draft
    /// is never overwritten by the read.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        isGenerating = false
        do {
            items = try await client.feed(limit: limit)
            loadedAt = .now
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        await loadPrompt()
        isLoading = false
    }

    private func loadPrompt() async {
        do {
            let info = try await client.serverInfo()
            cardImages.record(engine: info)
            guard info.supports(.feedGenerate) else { return }
            let stored = try await client.feedPrompt(engine: info)
            engine = info
            if !promptIsDirty { promptDraft = stored.prompt ?? "" }
            savedPrompt = stored.prompt
            promptAvailable = true
        } catch {
            // The card is an addition to the feed, not the feed: a
            // failed read leaves the rows and hides the card.
            promptAvailable = false
        }
    }

    /// Stores the draft (blank clears it). Answers whether it saved.
    @discardableResult
    public func savePrompt() async -> Bool {
        guard let engine, !isSavingPrompt else { return false }
        isSavingPrompt = true
        promptFailure = nil
        let trimmed = promptDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            let stored = try await client.setFeedPrompt(
                trimmed.isEmpty ? nil : trimmed, engine: engine
            )
            savedPrompt = stored.prompt
            promptDraft = stored.prompt ?? ""
            isSavingPrompt = false
            return true
        } catch {
            promptFailure = ownerFacingErrorText(for: error)
            isSavingPrompt = false
            return false
        }
    }

    /// Saves an edited draft first, then starts a generation run.
    public func generate() async {
        guard let engine,
            feedCanGenerate(draft: promptDraft, isSaving: isSavingPrompt, isGenerating: isGenerating)
        else { return }
        if promptIsDirty, await savePrompt() == false { return }
        promptFailure = nil
        do {
            _ = try await client.generateFeedPost(engine: engine)
            isGenerating = true
        } catch {
            promptFailure = ownerFacingErrorText(for: error)
        }
    }

    /// Loads when the screen appears, unless the last load is younger than
    /// `screenFreshnessInterval`: switching back to the screen shows the
    /// rows already there instead of fetching and rebuilding them.
    public func loadIfStale(now: Date) async {
        guard needsReloadOnAppear(
            loadedAt: loadedAt, now: now, maxAge: screenFreshnessInterval
        ) else { return }
        await load()
    }
}
