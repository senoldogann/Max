import Foundation

/// Composer attachments on `ChatSession` (docs/composer-attachments.md):
/// a picked file becomes a chip, prepares off the main actor, uploads
/// on pick with real progress, and is ready once maxd holds the
/// bytes. The chips belong to one conversation; leaving it removes
/// them and deletes their unclaimed uploads, so a chip never leaks
/// into another chat. Sending is the queue's work
/// (`ChatSessionQueue.swift`); this file owns the chips until then.
extension ChatSession {

    /// Whether the composer offers attaching: the engine lists
    /// `attachments`, the composer takes input, and no message is
    /// being edited (an edit carries no new files).
    public var canAttach: Bool {
        engineHasAttachments == true && canCompose && editingMessageID == nil
    }

    /// Whether Send is offered for the draft as it stands: text that
    /// is not blank, or a ready attachment, with no chip blocking.
    public var canSendDraft: Bool {
        composerDraftCanSend(
            text: draft, attachments: pendingAttachments, editing: editingMessageID != nil
        )
    }

    /// The limits in force: the engine's last published ones, or
    /// the design's table before a version answer.
    var currentAttachmentLimits: AttachmentPreparationLimits {
        AttachmentPreparationLimits(attachmentLimits)
    }

    /// Records the engine's version answer for attachments, beside
    /// `cardImages.record(engine:)` at the start and on the watch.
    func recordAttachmentCapability(engine info: VersionOut) {
        engineHasAttachments = info.supports(.attachments)
        if let limits = info.attachmentLimits {
            attachmentLimits = limits
        }
        attachmentLoader.record(engine: info)
    }

    /// The owner picked files: each becomes a chip and starts
    /// preparing and uploading at once. Over the count limit a pick
    /// becomes a failed chip naming the limit instead of vanishing,
    /// so the owner sees what was not taken; removing a chip and
    /// tapping Try again on it then takes it.
    public func addAttachments(_ picked: [PickedAttachment]) {
        guard canAttach, !isDiscarded else {
            // A pick the composer cannot take says so, not silence.
            if !picked.isEmpty, !isDiscarded { transcript.failure = attachmentFailureText() }
            return
        }
        // The chips belong to the chat open now; in a new chat the
        // first upload creates and binds its conversation.
        if attachmentConversationID == nil {
            attachmentConversationID = conversationID
        }
        let limits = currentAttachmentLimits
        // One failed chip names the limit; further over-limit
        // picks drop with their bytes, flooding nothing.
        var hasLimitChip = pendingAttachments.contains {
            $0.failureMessage == attachmentCountLimitText(limits.maxPerMessage)
        }
        for file in picked {
            let id = UUID()
            if pendingAttachments.count >= limits.maxPerMessage {
                guard !hasLimitChip else { continue }
                hasLimitChip = true
                attachmentWork[id] = AttachmentWork(picked: file)
                pendingAttachments.append(PendingAttachment(
                    id: id, name: file.name,
                    kind: attachmentKindHint(name: file.name, limits: limits),
                    byteSize: file.data.count,
                    state: .failed(message: attachmentCountLimitText(limits.maxPerMessage))
                ))
                continue
            }
            attachmentWork[id] = AttachmentWork(picked: file)
            pendingAttachments.append(PendingAttachment(
                id: id, name: file.name,
                kind: attachmentKindHint(name: file.name, limits: limits),
                byteSize: file.data.count
            ))
            startAttachmentWork(id: id)
        }
    }

    /// The owner removed a chip: its upload is cancelled, a stored
    /// upload is deleted best effort, and the chip and its bytes go.
    /// An upload that lands after the delete is swept by maxd.
    public func removePendingAttachment(id: UUID) {
        guard let chip = pendingAttachments.first(where: { $0.id == id }) else { return }
        attachmentTasks[id]?.cancel()
        attachmentTasks[id] = nil
        pendingAttachments.removeAll { $0.id == id }
        attachmentWork[id] = nil
        if chip.isReady || chip.isUploading || chip.failureMessage != nil {
            // Explicit removal deletes even a journal claim.
            deleteUploadedAttachment(id: id, force: true)
        }
        if pendingAttachments.isEmpty {
            attachmentConversationID = nil
        }
    }

    /// Try again on a failed chip: the same id and the same bytes go
    /// again, preparing first when preparation never finished. The
    /// upload is idempotent on maxd, so a retry after a lost answer
    /// stores nothing twice.
    public func retryPendingAttachment(id: UUID) {
        guard let chip = pendingAttachments.first(where: { $0.id == id }),
            chip.failureMessage != nil, attachmentWork[id] != nil, !isDiscarded
        else { return }
        let limits = currentAttachmentLimits
        let others = pendingAttachments.filter { $0.id != id }.count
        guard others < limits.maxPerMessage else {
            updateChip(id: id) {
                $0.state = .failed(message: attachmentCountLimitText(limits.maxPerMessage))
            }
            return
        }
        startAttachmentWork(id: id)
    }

    /// Every chip leaves, as the conversation they belong to is
    /// left: uploads cancel and stored uploads are deleted best
    /// effort, unless the send just claimed them
    /// (`deleteUploaded: false`) or the chat itself was deleted,
    /// which took its attachments with it.
    func clearPendingAttachments(deleteUploaded: Bool = true) {
        let chips = pendingAttachments
        for task in attachmentTasks.values { task.cancel() }
        attachmentTasks = [:]
        pendingAttachments = []
        attachmentWork = [:]
        attachmentConversationID = nil
        guard deleteUploaded else { return }
        for id in attachmentIDsToDelete(
            chips: chips, journalReferenced: journalReferencedAttachmentIDs
        ) {
            deleteUploadedAttachment(id: id)
        }
    }

    /// The chips leave unless they belong to `id`, the conversation
    /// being entered: a selection change never carries them across,
    /// and reopening their own chat keeps them.
    func clearPendingAttachments(unlessBoundTo id: String?) {
        if attachmentConversationID != id {
            clearPendingAttachments()
        }
    }

    /// Puts attachments on the queued bubble of one journal entry,
    /// as the send and the pending-bubble restore draw it.
    func setBubbleAttachments(_ attachments: [ChatAttachment], messageID: UUID) {
        guard !attachments.isEmpty,
            let index = transcript.messages.firstIndex(where: { $0.id == messageID })
        else { return }
        transcript.messages[index].attachments = attachments
    }

    /// A journal entry under review gives its attachments back as
    /// ready chips, so resending the reviewed text carries its
    /// files again. Chips already in the composer are the owner's
    /// newer picks and are never replaced.
    @discardableResult
    func restoreAttachmentChips(from post: PendingChatSend) -> Bool {
        guard let journal = post.attachments, !journal.isEmpty,
            pendingAttachments.isEmpty
        else { return false }
        pendingAttachments = journal.map(PendingAttachment.init)
        attachmentConversationID = post.conversationID
        for chip in pendingAttachments {
            attachmentWork[chip.id] = AttachmentWork()
        }
        return true
    }

    /// The uploads the journal still claims.
    var journalReferencedAttachmentIDs: Set<String> {
        journalReferencedAttachmentIDs(posts: posts, retryPost: retryPost)
    }

    /// The chips a replaced session handed over, adopted when this
    /// session is on the conversation they belong to. One that was
    /// preparing or uploading there comes back failed with its
    /// bytes kept, so Try again finishes it here; a ready chip
    /// stays ready, its upload already stored. Chips for another
    /// conversation are deleted best effort, never carried across.
    func adoptHandoverAttachments(_ handover: ChatSessionHandover) {
        guard !handover.pendingAttachments.isEmpty else { return }
        // Chips already held here, or for another conversation,
        // are not adopted: their uploads delete best effort
        // instead of leaking, journal claims and held ids aside.
        guard pendingAttachments.isEmpty,
            handover.attachmentConversationID == conversationID
        else {
            for id in attachmentIDsToDelete(
                chips: handover.pendingAttachments,
                journalReferenced: journalReferencedAttachmentIDs,
                alreadyHeld: Set(pendingAttachments.map(\.id))
            ) {
                deleteUploadedAttachment(id: id)
            }
            return
        }
        pendingAttachments = handover.pendingAttachments.map { chip in
            var chip = chip
            if chip.state == .preparing || chip.isUploading {
                chip.state = .failed(message: attachmentFailureText())
            }
            return chip
        }
        attachmentWork = handover.attachmentWork
        attachmentConversationID = handover.attachmentConversationID
    }

    /// One chip's work, started or restarted: prepare, then upload.
    /// The task is kept so removal and leaving the chat can cancel
    /// it; a finished task left in the table cancels harmlessly.
    private func startAttachmentWork(id: UUID) {
        attachmentTasks[id]?.cancel()
        attachmentTasks[id] = Task { [weak self] in
            await self?.runAttachment(id: id)
        }
    }

    /// Prepares one chip if it needs it, binds it to the open
    /// conversation (creating the chat on the first pick in a new
    /// one, as the first send would) and uploads it. Every step
    /// re-checks the chip still exists: removal, leaving the chat
    /// and a replacing session all take the chip away under it.
    private func runAttachment(id: UUID) async {
        guard let prepared = await preparedAttachment(id: id) else { return }
        let limits = currentAttachmentLimits
        let conversationID: String
        do {
            guard let ensured = try await ensureConversationID() else {
                if !isDiscarded { failChip(id: id, message: attachmentFailureText()) }
                return
            }
            conversationID = ensured
        } catch {
            if !Task.isCancelled { failChip(id: id, message: attachmentFailureText()) }
            return
        }
        guard !Task.isCancelled, chipExists(id: id) else { return }
        if let bound = attachmentConversationID, bound != conversationID {
            // Chips of another conversation leave together.
            clearPendingAttachments()
            return
        }
        // The total is judged here, after the conversation exists
        // and with no await before uploading: chips racing a new
        // chat's creation otherwise pass against a stale total.
        let others = pendingAttachments
            .filter { $0.id != id && ($0.isReady || $0.isUploading) }
            .reduce(0) { $0 + $1.byteSize }
        guard others + prepared.data.count <= limits.maxMessageBytes else {
            failChip(id: id, message: AttachmentPreparationFailure
                .tooLarge(limitBytes: limits.maxMessageBytes).ownerText)
            return
        }
        attachmentConversationID = conversationID
        updateChip(id: id) { $0.state = .uploading(progress: 0) }
        do {
            try await client.uploadAttachment(
                id: id, conversationID: conversationID, filename: prepared.name,
                data: prepared.data, contentType: prepared.contentType,
                progress: { [weak self] fraction in
                    guard let self else { return }
                    Task { @MainActor in
                        self.attachmentUploadProgress(id: id, fraction: fraction)
                    }
                }
            )
        } catch {
            if !Task.isCancelled, !(error is CancellationError) {
                failChip(
                    id: id,
                    message: attachmentUploadFailureText(error, limits: limits)
                )
            }
            return
        }
        // Removed while the upload landed: the delete the removal
        // sent may have raced it, so send it again now it is stored.
        guard chipExists(id: id) else {
            deleteUploadedAttachment(id: id)
            return
        }
        updateChip(id: id) { $0.state = .ready }
        // maxd holds the bytes now; the prepared copy goes.
        attachmentWork[id]?.prepared = nil
        attachmentWork[id]?.picked = nil
    }

    /// The chip's prepared bytes, preparing off the main actor when
    /// they are not made yet. Nil when the chip is gone, its work
    /// was taken away, or preparation failed it.
    private func preparedAttachment(id: UUID) async -> PreparedAttachment? {
        guard let work = attachmentWork[id] else { return nil }
        if let prepared = work.prepared { return prepared }
        guard let picked = work.picked else { return nil }
        updateChip(id: id) { $0.state = .preparing }
        let limits = currentAttachmentLimits
        let result = await Task.detached(priority: .userInitiated) {
            prepareAttachment(picked, limits: limits)
        }.value
        guard !Task.isCancelled, chipExists(id: id) else { return nil }
        switch result {
        case .failure(let failure):
            failChip(id: id, message: failure.ownerText)
            return nil
        case .success(let prepared):
            attachmentWork[id]?.prepared = prepared
            attachmentWork[id]?.picked = nil
            updateChip(id: id) { chip in
                chip.name = prepared.name
                chip.kind = prepared.kind
                chip.byteSize = prepared.data.count
                chip.previewData = prepared.previewData
                chip.width = prepared.width
                chip.height = prepared.height
            }
            return prepared
        }
    }

    /// Real upload progress on the chip, in steps coarse enough
    /// that the composer does not redraw on every packet.
    private func attachmentUploadProgress(id: UUID, fraction: Double) {
        updateChip(id: id) { chip in
            guard case .uploading(let current) = chip.state,
                fraction >= 1 || fraction - current >= 0.01
            else { return }
            chip.state = .uploading(progress: min(max(fraction, 0), 1))
        }
    }

    private func chipExists(id: UUID) -> Bool {
        pendingAttachments.contains { $0.id == id }
    }

    private func updateChip(id: UUID, _ change: (inout PendingAttachment) -> Void) {
        guard let index = pendingAttachments.firstIndex(where: { $0.id == id })
        else { return }
        change(&pendingAttachments[index])
    }

    private func failChip(id: UUID, message: String) {
        updateChip(id: id) { $0.state = .failed(message: message) }
    }

    /// Deletes one stored upload best effort. A journal claim is
    /// never deleted here; only explicit chip removal (`force`)
    /// may, so review files survive clears and handovers.
    private func deleteUploadedAttachment(id: UUID, force: Bool = false) {
        if !force, journalReferencedAttachmentIDs.contains(id.uuidString.lowercased()) {
            return
        }
        let client = self.client
        Task { try? await client.deleteAttachment(id: id.uuidString.lowercased()) }
    }
}

/// The chip's generic failure: the upload or the conversation
/// creation did not answer. The bytes stay for Try again.
func attachmentFailureText() -> String {
    String(localized: "Could not attach the file. Try again.", bundle: .module)
}

/// The failed chip over the count limit names the limit.
func attachmentCountLimitText(_ limit: Int) -> String {
    String(localized: "You can attach up to \(limit) files.", bundle: .module)
}

/// Why a slash-leading draft with chips did not send; the chips
/// and the text both stay in the composer.
func attachmentsWithSkillText() -> String {
    String(localized: "Attachments cannot be sent with a skill command.", bundle: .module)
}

