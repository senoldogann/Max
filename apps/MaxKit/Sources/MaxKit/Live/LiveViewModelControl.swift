import Foundation

/// Taking control of a run from the live view, sending the owner's
/// input while they hold it, and handing it back. The engine's control
/// answer is the state; these methods only ask and send, in order.
extension LiveViewModel {
    /// Takes control of the named run for the owner, optionally to
    /// finish the current step themselves. The engine's answer, not
    /// this call, is what turns capture on.
    public func takeControl(finishStep: Bool) async {
        guard canTakeControl, let controlRunID else { return }
        await enqueueControl {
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
        await enqueueControl {
            for batch in waiting {
                try await self.client.sendInput(runID: controlRunID, events: batch)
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
        controlSendTask = Task {
            await previous?.value
            do {
                for batch in batches {
                    try await client.sendInput(runID: runID, events: batch)
                }
            } catch {
                controlErrorMessage = liveStreamErrorText(for: error)
            }
        }
    }

    private func enqueueControl(
        _ work: @escaping @MainActor () async throws -> Void
    ) async {
        let previous = controlSendTask
        let task = Task {
            await previous?.value
            do {
                try await work()
                controlErrorMessage = nil
            } catch {
                controlErrorMessage = liveStreamErrorText(for: error)
            }
        }
        controlSendTask = task
        await task.value
    }
}
