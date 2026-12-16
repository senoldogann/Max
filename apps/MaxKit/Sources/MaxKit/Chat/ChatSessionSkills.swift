import Foundation

extension ChatSession {
    var canUseSkillComposer: Bool {
        editingMessageID == nil && supportsSkills && conversationAllowsSkills
            && isConnected && !isReadOnly && !isLoading && !isDiscarded
    }

    /// The composer button is the only path that can authorize a skill send.
    /// Voice, question answers and other producers never come through it.
    /// A composer send never reads its reply aloud, dictated or typed (task 880);
    /// the reply's Read aloud action is the owner's way to hear it.
    func sendFromComposer(language: String) async {
        if editingMessageID != nil {
            await send(spoken: false, language: language)
            return
        }
        let parsed = SkillSlashDraft(draft)
        guard parsed.isSlashLeading else {
            await queueDraft(spoken: false, language: language, slash: nil)
            return
        }
        guard !draftIsDictated, canUseSkillComposer, let slug = parsed.runnableSlug else {
            if parsed.pickerPrefix != "" { skillIssue = .unavailable }
            return
        }
        guard skillReviewSlug != slug, let pin = skillPin, pin.slug == slug else {
            skillIssue = skillReviewSlug == slug ? (skillIssue ?? .changed) : .unavailable
            return
        }
        guard skillCatalog?.contains(where: { $0.id == pin.id && $0.revision == pin.revision }) == true else {
            skillReviewSlug = slug
            skillIssue = skillCatalog?.contains(where: { $0.slug == slug }) == true ? .changed : .unavailable
            return
        }
        let request = PendingSkillInvocation(skillID: pin.id, revision: pin.revision, arguments: parsed.arguments)
        await queueDraft(spoken: false, language: language, slash: .skill(request))
    }

    /// Only a supported engine promises its provider boundary treats slash prose
    /// as data. The old engine never gets these raw bytes, even as literal text.
    func sendSlashAsText(language: String) async {
        let parsed = SkillSlashDraft(draft)
        guard editingMessageID == nil, supportsSkills, isConnected, !isReadOnly, !isLoading,
              parsed.isSlashLeading, parsed.pickerPrefix != "" else {
            return
        }
        await queueDraft(spoken: false, language: language, slash: .literal)
    }

    func chooseSkill(_ item: SkillSummary, in scope: UUID) {
        let parsed = SkillSlashDraft(draft)
        guard scope == skillScope, canUseSkillComposer, !draftIsDictated,
              let prefix = parsed.slug, item.slug.hasPrefix(prefix),
              skillCatalog?.contains(where: { $0.id == item.id && $0.revision == item.revision }) == true
        else { return }
        skillReviewSlug = nil
        skillIssue = nil
        skillPin = item
        setDraft("/" + item.slug + " " + parsed.arguments)
        isComposerFocusRequested = true
    }

    func skillDraftEdited(previous: String) {
        let parsed = SkillSlashDraft(draft)
        if skillPin?.slug != parsed.runnableSlug { skillPin = nil }
        if skillReviewSlug != parsed.runnableSlug { skillReviewSlug = nil }
        if SkillSlashDraft(previous).slug != parsed.slug { skillIssue = nil }
        pinCurrentDraftIfPossible()
    }

    func markRestoredSkillDraftForReview() {
        skillPin = nil
        skillReviewSlug = SkillSlashDraft(draft).runnableSlug
        skillIssue = skillReviewSlug == nil ? nil : .changed
    }

    func invalidateSkillScope() {
        skillScope = UUID()
        skillCatalogRequest = nil
        skillCatalog = nil
        markRestoredSkillDraftForReview()
    }

    func updateSkillCapability(_ supported: Bool) {
        if engineHasSkills == true, !supported { invalidateSkillScope() }
        engineHasSkills = supported
    }

    func invalidateSkillCatalog() {
        skillCatalog = nil
        skillCatalogRequest = nil
        requestSkillCatalog()
    }

    func requestSkillCatalog() {
        Task { await loadSkillCatalogIfNeeded() }
    }

    /// One authenticated read for the local picker, never one per keystroke.
    func loadSkillCatalogIfNeeded() async {
        guard canUseSkillComposer, SkillSlashDraft(draft).isSlashLeading, skillCatalog == nil,
              skillCatalogRequest == nil
        else { return }
        let request = UUID()
        let scope = skillScope
        skillCatalogRequest = request
        let catalog = try? await client.listSkills()
        guard scope == skillScope, skillCatalogRequest == request, canUseSkillComposer else { return }
        skillCatalogRequest = nil
        guard let catalog else {
            skillIssue = .unavailable
            return
        }
        skillCatalog = catalog
        pinCurrentDraftIfPossible()
    }

    private func pinCurrentDraftIfPossible() {
        guard canUseSkillComposer, !draftIsDictated, skillPin == nil,
              let slug = SkillSlashDraft(draft).runnableSlug, skillReviewSlug != slug
        else { return }
        skillPin = skillCatalog?.first(where: { $0.slug == slug })
        if skillPin != nil { skillIssue = nil }
    }
}

extension SkillDraftIssue {
    var ownerText: String {
        switch self {
        case .changed: String(localized: "Skill changed. Review it before sending.", table: "Chat", bundle: .module)
        case .unavailable: String(localized: "Skill is no longer available.", table: "Chat", bundle: .module)
        }
    }
}

extension ChatSession {
    /// An unanswered idempotent invocation stays bound to its UUID and
    /// revision; reconnect replays it, even if its catalog entry has changed.
    func handleSlashPostFailure(_ post: PendingChatSend, error: any Error) async -> Bool {
        guard let live = posts.first(where: { $0.id == post.id }), !isRecovered(live, held: heldRecoveredIDs)
        else { return true }
        switch chatLoadFailure(for: error) {
        case .gone:
            return false
        case .transient:
            await applyConnectionSignal(.unreachable, error: error, saveCache: false)
            return true
        case .unauthorized:
            await applyConnectionSignal(.unauthorized, error: error, saveCache: false)
            return true
        case .updateNeeded:
            deferPendingForReview(live, skillIssue: .unavailable)
            await applyConnectionSignal(.updateNeeded(.app), error: error, saveCache: false)
            return true
        case .persistent:
            let issue: SkillDraftIssue = SkillFailure.reason(for: error) == .changed ? .changed : .unavailable
            deferPendingForReview(live, skillIssue: issue)
            if conversationID == live.conversationID, draft.isEmpty {
                reviewPendingMessage(live.id)
            } else {
                invalidateSkillCatalog()
            }
            return true
        }
    }
}
