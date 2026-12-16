import Foundation

/// Taking control of a run from the live view, sending the owner's
/// input while they hold it, and handing it back. The engine's control
/// answer is the state; these methods only ask and send, in order.
extension LiveViewModel {
    /// Whether the take-control buttons show for the named run.
    public var canTakeControl: Bool {
        liveCanTakeControl(
            available: remoteInputAvailable && !browserState.isReconnecting && !browserState.isEnded,
            holder: browserState.holder,
            holderRunID: browserState.holderRunID, runID: controlRunID
        )
    }

    /// Whether input may travel now: only while the owner holds the run.
    public var canSendInput: Bool {
        liveInputAllowed(
            available: remoteInputAvailable && !browserState.isReconnecting && !browserState.isEnded,
            holder: browserState.holder,
            holderRunID: browserState.holderRunID, runID: controlRunID
        )
    }

    /// Takes control of the named run for the owner, optionally to
    /// finish the current step themselves. The engine's answer, not
    /// this call, is what turns capture on.
    public func takeControl(finishStep: Bool) async {
        guard canTakeControl, let controlRunID else { return }
        let epoch = controlEpoch
        await enqueueControl(epoch: epoch) {
            guard self.canTakeControl, self.isCurrentControl(epoch, runID: controlRunID) else {
                return
            }
            try await self.client.takeControl(runID: controlRunID, finishStep: finishStep)
        }
    }

    /// Hands the run back; input still waiting travels first, so the
    /// run continues from the page exactly as the owner left it.
    public func handBack() async {
        guard canSendInput, let controlRunID else { return }
        inputFlushTask?.cancel()
        inputFlushTask = nil
        let waiting = inputBatcher.flush()
        let epoch = controlEpoch
        await enqueueControl(epoch: epoch) {
            try await self.sendBatches(waiting, runID: controlRunID, epoch: epoch)
            guard self.canSendInput, self.isCurrentControl(epoch, runID: controlRunID) else {
                return
            }
            try await self.client.handBack(runID: controlRunID)
        }
    }

    /// Sends the owner's input for the held run, batched: full batches
    /// leave at once, the rest within a short flush, so a drag's moves
    /// do not become a message each. Dropped unless the owner holds
    /// the run, and nothing of it is kept after sending.
    public func sendInput(_ events: [LiveInputEvent]) {
        guard canSendInput, let controlRunID, !events.isEmpty else { return }
        let full = inputBatcher.add(events)
        if !full.isEmpty {
            enqueueInput(full, runID: controlRunID)
        }
        inputFlushTask?.cancel()
        inputFlushTask = Task {
            try? await Task.sleep(for: .milliseconds(50))
            guard !Task.isCancelled else { return }
            self.flushInput()
        }
    }

    private func flushInput() {
        guard canSendInput, let controlRunID else {
            inputBatcher = LiveInputBatcher()
            return
        }
        let waiting = inputBatcher.flush()
        if !waiting.isEmpty {
            enqueueInput(waiting, runID: controlRunID)
        }
    }

    private func enqueueInput(_ batches: [[LiveInputEvent]], runID: String) {
        let previous = controlSendTask
        let epoch = controlEpoch
        controlSendTask = Task {
            await previous?.value
            do {
                try await sendBatches(batches, runID: runID, epoch: epoch)
            } catch {
                if isCurrentControl(epoch, runID: runID) {
                    controlErrorMessage = liveStreamErrorText(for: error)
                }
            }
        }
    }

    private func sendBatches(
        _ batches: [[LiveInputEvent]], runID: String, epoch: UInt64
    ) async throws {
        for batch in batches {
            guard canSendInput, isCurrentControl(epoch, runID: runID) else { return }
            try await client.sendInput(runID: runID, events: batch)
        }
    }

    func discardControlWork() {
        controlEpoch &+= 1
        inputBatcher = LiveInputBatcher()
        inputFlushTask?.cancel()
        inputFlushTask = nil
        controlSendTask?.cancel()
        controlSendTask = nil
    }

    private func isCurrentControl(_ epoch: UInt64, runID: String) -> Bool {
        !Task.isCancelled && epoch == controlEpoch && controlRunID == runID
    }

    private func enqueueControl(
        epoch: UInt64, _ work: @escaping @MainActor () async throws -> Void
    ) async {
        let previous = controlSendTask
        let task = Task {
            await previous?.value
            guard !Task.isCancelled, epoch == controlEpoch else { return }
            do {
                try await work()
                if epoch == controlEpoch { controlErrorMessage = nil }
            } catch {
                if epoch == controlEpoch {
                    controlErrorMessage = liveStreamErrorText(for: error)
                }
            }
        }
        controlSendTask = task
        await task.value
    }
}
