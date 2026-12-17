import AVFoundation
import SwiftUI

/// Loading the clip and its share copy, split out of
/// `VideoViewer.swift` for the 400-line rule. `load` is
/// internal, not private, because the body calls it there.
extension VideoViewer {
    /// Loads the clip once and plays it from the bubble's place.
    /// The first load forces past the failure memory when the
    /// bubble's download failed; "Try again" always does.
    func load() async {
        guard player == nil else { return }
        guard let loader,
            let lease = await loader.videoFile(
                id: attachment.id, name: attachment.name,
                forceRefresh: forceRefresh || loadAttempt > 0
            )
        else {
            if !Task.isCancelled { failed = true }
            return
        }
        // Dismissed while loading: `onDisappear` already ran, so
        // the lease goes back and the temporary file with it.
        guard !Task.isCancelled else {
            lease.release()
            return
        }
        self.lease = lease
        let player = AVPlayer(url: lease.url)
        self.player = player
        rateObservation = InlineVideoPlayback.shared.watch(player) { isPlaying = $0 }
        let resumeTime = shareResumeTime ?? startTime
        if resumeTime > 0 {
            await player.seek(
                to: CMTime(seconds: resumeTime, preferredTimescale: 600),
                toleranceBefore: .zero, toleranceAfter: .zero
            )
            currentTime = resumeTime
        }
        if !Task.isCancelled, shareResumeTime == nil {
            startPlaying(player)
        }
        shareResumeTime = nil
        // Library Share stages fresh at tap time (923).
        if libraryExport == nil {
            await prepareShareCopy(of: lease.url)
        }
    }

    /// The share sheet's copy, under the attachment's own safe
    /// name instead of the cache file's: a link where the file
    /// system allows, a copy where it does not. This view owns
    /// it and deletes it in `tearDown`; a dismissal during the
    /// copy deletes it here, where `tearDown` already ran.
    private func prepareShareCopy(of url: URL) async {
        let name = attachment.name
        let kind = attachment.kind
        let copy = await Task.detached(priority: .userInitiated) {
            try? linkAttachmentTempFile(source: url, name: name, kind: kind)
        }.value
        guard let copy else { return }
        guard !Task.isCancelled else {
            removeAttachmentTempFile(copy)
            return
        }
        shareURL = copy
    }
}
