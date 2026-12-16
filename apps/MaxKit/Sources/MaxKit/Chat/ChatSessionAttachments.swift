import Foundation

/// Composer attachments on `ChatSession` (docs/composer-attachments.md):
/// a picked file becomes a chip, prepares off the main actor, uploads
/// on pick with real progress, and is ready once maxd holds the bytes.
/// The chips belong to one conversation; leaving it removes them and
/// deletes their unclaimed uploads. Sending is the queue's work.
extension ChatSession {

    /// Whether the composer offers attaching: the engine lists
    /// `attachments`, the composer takes input, and no edit is open.
    public var canAttach: Bool {
        engineHasAttachments == true && canCompose && editingMessageID == nil
    }

    /// Whether Send is offered for the draft as it stands.
    public var canSendDraft: Bool {
        composerDraftCanSend(
            text: draft, attachments: pendingAttachments, editing: editingMessageID != nil
        )
    }

    /// The limits in force, or the design's table before an answer.
    var currentAttachmentLimits: AttachmentPreparationLimits {
        AttachmentPreparationLimits(attachmentLimits)
    }

    /// Records the engine's version answer for attachments: the
    /// limits and the loader. Whether the engine lists the feature
    /// follows `engineInfo`, set right after this.
    func recordAttachmentCapability(engine info: VersionOut) {
        if let limits = info.attachmentLimits {
            attachmentLimits = limits
        }
        attachmentLoader.record(engine: info)
    }

    /// The owner picked files: each becomes a chip and starts
    /// preparing and uploading at once. Over the count limit a pick
    /// becomes a failed chip naming the limit instead of vanishing;
    /// removing a chip and tapping Try again on it then takes it.
    /// `selectionGeneration` is the chat selection the pick started
    /// in, captured before the picker loaded its files (task 720): a
    /// load that finishes after a chat switch belongs to the chat it
    /// started in and is dropped, never bound to the new chat.
    public func addAttachments(
        _ picked: [PickedAttachment], selectionGeneration pickedIn: UInt64
    ) {
        guard pickedIn == selectionGeneration else {
            for file in picked {
                discardAttachmentWorkFiles(AttachmentWork(picked: file))
            }
            return
        }
        guard canAttach, !isDiscarded else {
            // A pick the composer cannot take says so, not silence;
            // an owned temp copy of one goes with the refusal.
            for file in picked {
                discardAttachmentWorkFiles(AttachmentWork(picked: file))
            }
            if !picked.isEmpty, !isDiscarded { transcript.failure = attachmentFailureText() }
            return
        }
        // The chips belong to the chat open now.
        if attachmentConversationID == nil {
            attachmentConversationID = conversationID
        }
        let limits = currentAttachmentLimits
        // One failed chip names the limit; further picks drop.
        var hasLimitChip = pendingAttachments.contains {
            $0.failureMessage == attachmentCountLimitText(limits.maxPerMessage)
        }
        for file in picked {
            let id = UUID()
            if pendingAttachments.count >= limits.maxPerMessage {
                guard !hasLimitChip else {
                    discardAttachmentWorkFiles(AttachmentWork(picked: file))
                    continue
                }
                hasLimitChip = true
                attachmentWork[id] = AttachmentWork(picked: file)
                pendingAttachments.append(PendingAttachment(
                    id: id, name: file.name,
                    kind: attachmentKindHint(name: file.name, limits: limits),
                    byteSize: file.byteSize,
                    state: .failed(message: attachmentCountLimitText(limits.maxPerMessage))
                ))
                continue
            }
            attachmentWork[id] = AttachmentWork(picked: file)
            pendingAttachments.append(PendingAttachment(
                id: id, name: file.name,
                kind: attachmentKindHint(name: file.name, limits: limits),
                byteSize: file.byteSize
            ))
            startAttachmentWork(id: id)
        }
    }

    /// The owner removed a chip: its upload is cancelled, a stored
    /// upload is deleted best effort, and the chip and its work go.
    public func removePendingAttachment(id: UUID) {
        guard let chip = pendingAttachments.first(where: { $0.id == id }) else { return }
        attachmentTasks[id]?.cancel()
        attachmentTasks[id] = nil
        pendingAttachments.removeAll { $0.id == id }
        discardAttachmentWorkFiles(attachmentWork[id])
        attachmentWork[id] = nil
        if chip.isReady || chip.isUploading || chip.failureMessage != nil {
            // Explicit removal deletes even a journal claim.
            deleteUploadedAttachment(id: id, force: true)
        }
        if pendingAttachments.isEmpty {
            attachmentConversationID = nil
        }
    }

    /// Try again on a failed chip: the same id and the same bytes
    /// (or prepared video file) go again, preparing first when
    /// preparation never finished. The upload is idempotent.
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

    /// Every chip leaves, as their conversation is left: uploads
    /// cancel and stored uploads are deleted best effort, unless
    /// the send just claimed them (`deleteUploaded: false`).
    func clearPendingAttachments(deleteUploaded: Bool = true) {
        let chips = pendingAttachments
        for task in attachmentTasks.values { task.cancel() }
        attachmentTasks = [:]
        // A prepared video's temp file goes with its chip.
        for work in attachmentWork.values { discardAttachmentWorkFiles(work) }
        pendingAttachments = []
        attachmentWork = [:]
        attachmentConversationID = nil
        guard deleteUploaded else { return }
        for id in attachmentIDsToDelete(
            chips: chips, journalReferenced: journalReferencedIDs
        ) {
            deleteUploadedAttachment(id: id)
        }
    }

    /// The chips leave unless they belong to `id`, the conversation
    /// being entered; reopening their own chat keeps them.
    func clearPendingAttachments(unlessBoundTo id: String?) {
        if attachmentConversationID != id {
            clearPendingAttachments()
        }
    }

    /// Puts attachments on the queued bubble of one journal entry.
    func setBubbleAttachments(_ attachments: [ChatAttachment], messageID: UUID) {
        guard !attachments.isEmpty,
            let index = transcript.messages.firstIndex(where: { $0.id == messageID })
        else { return }
        transcript.messages[index].attachments = attachments
    }

    /// A journal entry under review gives its attachments back as
    /// ready chips. Chips already in the composer are never replaced.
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

    var journalReferencedIDs: Set<String> {
        journalReferencedAttachmentIDs(posts: posts, retryPost: retryPost)
    }

    /// The chips a replaced session handed over, adopted when this
    /// session is on the conversation they belong to. One that was
    /// preparing or uploading comes back failed with its bytes kept,
    /// so Try again finishes it here; a ready chip stays ready.
    /// Chips for another conversation are deleted best effort.
    func adoptHandoverAttachments(_ handover: ChatSessionHandover) {
        guard !handover.pendingAttachments.isEmpty else { return }
        // Chips already held here, or for another conversation,
        // are not adopted: their uploads delete best effort
        // instead of leaking, journal claims and held ids aside.
        guard pendingAttachments.isEmpty,
            handover.attachmentConversationID == conversationID
        else {
            // The handed-over chips leave; their prepared temp
            // files go too, except a chip this session already
            // holds, whose file is the same one its retry needs.
            let held = Set(pendingAttachments.map(\.id))
            for (id, work) in handover.attachmentWork where !held.contains(id) {
                discardAttachmentWorkFiles(work)
            }
            for id in attachmentIDsToDelete(
                chips: handover.pendingAttachments,
                journalReferenced: journalReferencedIDs,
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
    /// The task is kept so removal can cancel it.
    private func startAttachmentWork(id: UUID) {
        attachmentTasks[id]?.cancel()
        let generation = selectionGeneration
        attachmentTasks[id] = Task { [weak self] in
            await self?.runAttachment(id: id, selectionGeneration: generation)
        }
    }

    /// Prepares one chip, binds it to the open conversation and
    /// uploads it, re-checking the chip still exists.
    private func runAttachment(id: UUID, selectionGeneration generation: UInt64) async {
        guard let prepared = await preparedAttachment(id: id) else { return }
        // The chat switched while preparing: an unbound chip must not
        // bind its upload to the chat now open (task 720).
        guard generation == selectionGeneration else {
            removePendingAttachment(id: id)
            return
        }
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
        guard generation == selectionGeneration else {
            removePendingAttachment(id: id)
            return
        }
        if let bound = attachmentConversationID, bound != conversationID {
            clearPendingAttachments()
            return
        }
        // The total is judged here, with no await before uploading.
        let others = pendingAttachments
            .filter { $0.id != id && ($0.isReady || $0.isUploading) }
            .map { (kind: $0.kind, byteSize: $0.byteSize) }
        if let totalLimit = attachmentTotalLimitExceeded(
            others + [(kind: prepared.kind, byteSize: prepared.byteSize)],
            limits: limits
        ) {
            failChip(id: id, message: AttachmentPreparationFailure
                .tooLarge(limitBytes: totalLimit).ownerText)
            return
        }
        attachmentConversationID = conversationID
        updateChip(id: id) { $0.state = .uploading(progress: 0) }
        do {
            try await uploadPrepared(
                id: id, conversationID: conversationID, prepared: prepared
            )
        } catch {
            if !Task.isCancelled, !(error is CancellationError) {
                failChip(
                    id: id,
                    message: attachmentUploadFailureText(
                        error, limits: limits, kind: prepared.kind
                    )
                )
            }
            return
        }
        // Removed while the upload landed: delete it again.
        guard chipExists(id: id) else {
            deleteUploadedAttachment(id: id)
            return
        }
        updateChip(id: id) { $0.state = .ready }
        // maxd holds the bytes now; the prepared copy goes.
        discardAttachmentWorkFiles(attachmentWork[id])
        attachmentWork[id]?.prepared = nil
        attachmentWork[id]?.picked = nil
    }

    /// One prepared chip's upload: a video from its temp file, every
    /// other kind from the bytes in hand, progress on the chip.
    private func uploadPrepared(
        id: UUID, conversationID: String, prepared: PreparedAttachment
    ) async throws {
        let progress: @Sendable (Double) -> Void = { [weak self] fraction in
            guard let self else { return }
            Task { @MainActor in
                self.attachmentUploadProgress(id: id, fraction: fraction)
            }
        }
        if let fileURL = prepared.fileURL {
            try await client.uploadAttachment(
                id: id, conversationID: conversationID, filename: prepared.name,
                fileURL: fileURL, contentType: prepared.contentType,
                progress: progress
            )
        } else {
            try await client.uploadAttachment(
                id: id, conversationID: conversationID, filename: prepared.name,
                data: prepared.data, contentType: prepared.contentType,
                progress: progress
            )
        }
    }

    /// The chip's prepared form, preparing off the main actor when
    /// it is not made yet. Nil when the chip is gone or failed.
    private func preparedAttachment(id: UUID) async -> PreparedAttachment? {
        guard let work = attachmentWork[id] else { return nil }
        if let prepared = work.prepared {
            // A prepared video whose temp file the system purged
            // prepares again from its kept source, when it has one.
            let fileGone = prepared.fileURL.map {
                !FileManager.default.fileExists(atPath: $0.path)
            } ?? false
            if !fileGone || work.picked == nil { return prepared }
            attachmentWork[id]?.prepared = nil
        }
        guard let picked = attachmentWork[id]?.picked else { return nil }
        updateChip(id: id) { $0.state = .preparing }
        let limits = currentAttachmentLimits
        let result = await Task.detached(priority: .userInitiated) {
            await preparePickedAttachment(picked, limits: limits)
        }.value
        guard !Task.isCancelled, chipExists(id: id) else {
            // Removed or left while preparing: the prepared temp
            // file is nobody's now, so it goes here.
            if case .success(let prepared) = result {
                discardAttachmentWorkFiles(AttachmentWork(prepared: prepared))
            }
            return nil
        }
        switch result {
        case .failure(let failure):
            failChip(id: id, message: failure.ownerText)
            return nil
        case .success(let prepared):
            attachmentWork[id]?.prepared = prepared
            // A video's picked source stays until ready, so a purged
            // temp file can prepare again.
            if picked.sourceURL == nil {
                attachmentWork[id]?.picked = nil
            }
            updateChip(id: id) { chip in
                chip.name = prepared.name
                chip.kind = prepared.kind
                chip.byteSize = prepared.byteSize
                chip.previewData = prepared.previewData
                chip.width = prepared.width
                chip.height = prepared.height
            }
            return prepared
        }
    }

    /// Real upload progress on the chip, in coarse steps.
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

    /// Deletes one stored upload best effort; a journal claim only
    /// on explicit chip removal (`force`).
    private func deleteUploadedAttachment(id: UUID, force: Bool = false) {
        if !force, journalReferencedIDs.contains(id.uuidString.lowercased()) {
            return
        }
        let client = self.client
        Task { try? await client.deleteAttachment(id: id.uuidString.lowercased()) }
    }
}

