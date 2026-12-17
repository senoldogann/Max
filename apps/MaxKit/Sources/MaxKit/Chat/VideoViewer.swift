import AVFoundation
import Combine
import SwiftUI

/// One video attachment full screen: the player on black, close
/// at the top left and a bottom bar over the picture scrim with
/// play/pause, the scrubber and share, as the image viewer draws
/// its bar. Presented as a full-screen cover on the iPhone and a
/// sheet on the Mac by `MessageAttachments`.
///
/// The player is a bare layer with these controls, not AVKit's
/// `VideoPlayer`: AVKit's fullscreen control cannot be hidden,
/// and its presentation would disappear this view and tear the
/// player down mid-playback; this viewer already is the full
/// screen. It loads through the session's `AttachmentLoader` —
/// the bubble's file is leased there, so expanding costs no
/// second fetch — plays from where the bubble had reached, and
/// releases its lease when it goes, deleting the temporary file
/// when no view holds it (task 646). Share hands over a
/// linked copy under the attachment's own safe name, which this
/// view owns and deletes when it goes. A failure says so with a
/// way back, never a blank black screen; "Try again" forces past
/// the loader's failure memory.
struct VideoViewer: View {
    let attachment: ChatAttachment
    let loader: AttachmentLoader?
    let startTime: Double
    /// The bubble's last download failed: the first load here
    /// retries past the failure memory instead of failing fast.
    let forceRefresh: Bool
    /// Library-opened only (task 923): Share rechecks first.
    var libraryExport: LibraryViewerExport? = nil

    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer?
    @State private var lease: VideoFileLease?
    @State private var shareURL: URL?
    @State private var rateObservation: NSKeyValueObservation?
    @State private var isPlaying = false
    @State private var currentTime = 0.0
    @State private var duration = 0.0
    @State private var isScrubbing = false
    @State private var wasPlayingBeforeScrub = false
    @State private var failed = false
    @State private var loadAttempt = 0
    /// Where playback resumes after a library Share (task 923).
    @State private var shareResumeTime: Double?
    /// Library identity held by this presentation (task 958).
    @State private var presentationToken: UUID?
    #if os(iOS)
        @State private var shareItem: LibraryShareItem?
        /// Captured at sheet show; stale dismissals stay inert.
        @State private var shareSheetCapture: (presentation: UUID?, itemID: String)?
    #endif
    @State private var clock = Timer.publish(every: 0.25, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack {
            Color.black
            content
            bars
        }
        .background(Color.black.ignoresSafeArea())
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-video-viewer")
        #if os(iOS)
            .statusBarHidden()
        #else
            .frame(minWidth: 720, minHeight: 560)
        #endif
        .task(id: loadAttempt) { await load() }
        .onAppear {
            if let libraryExport {
                presentationToken = libraryExport.viewerAppeared(known: presentationToken)
            }
        }
        .onReceive(clock) { _ in
            refreshClock()
        }
        .onDisappear {
            #if os(iOS)
                libraryExport?.viewerDisappeared(shareSheetUp: shareItem != nil)
                guard shareItem == nil else { return }
            #else
                libraryExport?.viewerDisappeared(shareSheetUp: false)
            #endif
            tearDown()
        }
        #if os(iOS)
            .onChange(of: libraryExport?.shareItem?.id) { _, _ in
                shareItem = libraryExport?.shareItem
                if let shareItem {
                    shareSheetCapture = (presentationToken, shareItem.id)
                }
            }
            .sheet(item: $shareItem) {
                LibraryShareSheet(url: $0.url)
                    .onDisappear {
                        if shareItem == nil || shareItem?.id == shareSheetCapture?.itemID {
                            libraryExport?.shareSheetDismissed(
                                presentation: shareSheetCapture?.presentation)
                        }
                    }
            }
        #endif
    }

    @ViewBuilder
    private var content: some View {
        if let player {
            VideoPlayerLayerView(player: player)
                .contentShape(Rectangle())
                .onTapGesture { togglePlayback(player) }
                .maxPointerCursor()
                .accessibilityHidden(true)
                .onReceive(
                    NotificationCenter.default.publisher(
                        for: AVPlayerItem.didPlayToEndTimeNotification,
                        object: player.currentItem
                    )
                ) { _ in
                    // Back to the first frame, ready to play again.
                    player.pause()
                    player.seek(to: .zero)
                    currentTime = 0
                }
        } else if failed {
            failureState
        } else {
            ProgressView()
                .tint(MaxTheme.ColorToken.cardText.color)
                .accessibilityLabel(Text(localized("Video", table: "Chat")))
        }
    }

    private var failureState: some View {
        VStack(spacing: 12) {
            MaxIcon.video.view(size: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.cardText.color)
            MaxTheme.text(
                localized("This video could not be loaded. Try again.", table: "Chat"),
                style: .body, color: .cardText
            )
            .multilineTextAlignment(.center)
            Button {
                failed = false
                loadAttempt += 1
            } label: {
                Text(localized("Try again", table: "Shared"))
                    .font(MaxTheme.TextStyle.body.font.weight(.semibold))
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .maxPointerCursor()
            .accessibilityIdentifier("chat-video-retry")
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    /// Close at the top left; the playback bar at the bottom,
    /// once the player is here.
    private var bars: some View {
        VStack(spacing: 0) {
            HStack {
                closeButton
                Spacer(minLength: 8)
            }
            Spacer(minLength: 0)
            if let caption = libraryExport?.caption {
                Text(verbatim: caption)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .multilineTextAlignment(.center)
                    .padding(.bottom, 4)
            }
            if player != nil || (libraryExport?.isPreparing ?? false) || libraryExport?.caption != nil {
                playbackBar
            }
        }
        .safeAreaPadding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 6)
    }

    private var playbackBar: some View {
        HStack(spacing: 12) {
            playPauseButton
            if duration > 0 {
                scrubber
                Text(verbatim: "\(timeText(currentTime)) / \(timeText(duration))")
                    .font(MaxTheme.TextStyle.caption.font.monospacedDigit())
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .accessibilityHidden(true)
            } else {
                Spacer(minLength: 8)
            }
            if let libraryExport {
                libraryShareButton(libraryExport)
            } else if let shareURL {
                shareButton(shareURL)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(
            Color.black.opacity(MaxTheme.Shadow.pictureBarScrimOpacity),
            in: RoundedRectangle(
                cornerRadius: MaxTheme.Radius.imageCard, style: .continuous
            )
        )
    }

    private var playPauseButton: some View {
        Button {
            if let player { togglePlayback(player) }
        } label: {
            VideoPlayPauseCircle(isPlaying: isPlaying)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .disabled(player == nil)
        .accessibilityLabel(
            Text(isPlaying ? localized("Pause video", table: "Chat") : localized("Play video", table: "Chat"))
        )
        .accessibilityIdentifier("chat-video-play-pause")
    }

    private var scrubber: some View {
        Slider(
            value: Binding(
                get: { min(currentTime, duration) },
                set: { seek(to: $0) }
            ),
            in: 0...duration
        ) { editing in
            if editing {
                isScrubbing = true
                wasPlayingBeforeScrub = isPlaying
                player?.pause()
            } else {
                isScrubbing = false
                if wasPlayingBeforeScrub, let player {
                    startPlaying(player)
                }
            }
        }
        .tint(MaxTheme.ColorToken.cardText.color)
        .accessibilityLabel(Text(localized("Video", table: "Chat")))
        .accessibilityIdentifier("chat-video-scrubber")
    }

    private func shareButton(_ url: URL) -> some View {
        ShareLink(item: url) {
            HStack(spacing: 6) {
                MaxIcon.share.view(size: 20)
                Text(localized("Share", table: "Chat"))
                    .font(MaxTheme.TextStyle.body.font)
            }
            .foregroundStyle(MaxTheme.ColorToken.cardText.color)
            .padding(.horizontal, 8)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityIdentifier("chat-video-share")
    }

    private func libraryShareButton(_ libraryExport: LibraryViewerExport) -> some View {
        LibraryViewerShareButton(export: libraryExport, identifier: "chat-video-share",
                                 isDisabled: player == nil) {
            // Capture at the tap, before the task starts.
            let presentation = libraryExport.presentation
            Task {
                await libraryExport.share(
                    presentation: presentation,
                    releasePlayback: releasePlaybackForExport, reload: reloadAfterShare,
                    clear: clearForLibraryRefusal, dismiss: { dismiss() })
            }
        }
    }

    /// Library Share (task 923): save place, end player and lease.
    private func releasePlaybackForExport() {
        shareResumeTime = currentTime
        tearDown()
    }

    /// Player back after Share, paused at the saved place.
    private func reloadAfterShare() {
        failed = false
        loadAttempt += 1
    }

    /// Refusal (task 923): drop the resume place too.
    private func clearForLibraryRefusal() {
        shareResumeTime = nil
        tearDown()
    }

    private var closeButton: some View {
        Button {
            dismiss()
        } label: {
            MaxIcon.close.view(size: MaxIcon.renderedSize)
                .frame(
                    width: MaxTheme.Spacing.chromeButtonSize,
                    height: MaxTheme.Spacing.chromeButtonSize
                )
        }
        .buttonStyle(MaxIconButtonStyle.picture)
        .accessibilityLabel(Text(localized("Close full screen", table: "Shared")))
        .accessibilityIdentifier("chat-video-close")
        #if os(macOS)
            .help(Text(localized("Close full screen", table: "Shared")))
        #endif
    }

    /// Loads the clip once and plays it from the bubble's place.
    /// The first load forces past the failure memory when the
    /// bubble's download failed; "Try again" always does.
    private func load() async {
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

    private func startPlaying(_ player: AVPlayer) {
        VideoAudioSession.activatePlayback()
        InlineVideoPlayback.shared.claim(player)
        player.play()
    }

    private func togglePlayback(_ player: AVPlayer) {
        if isPlaying {
            player.pause()
        } else {
            startPlaying(player)
        }
    }

    private func seek(to seconds: Double) {
        currentTime = seconds
        player?.seek(
            to: CMTime(seconds: seconds, preferredTimescale: 600),
            toleranceBefore: CMTime(seconds: 0.25, preferredTimescale: 600),
            toleranceAfter: CMTime(seconds: 0.25, preferredTimescale: 600)
        )
    }

    /// The scrubber's clock: the player's place and length,
    /// polled while the viewer is up. A scrub owns `currentTime`
    /// until it ends, so the poll never fights the thumb.
    private func refreshClock() {
        guard let player else { return }
        if !isScrubbing {
            let seconds = player.currentTime().seconds
            if seconds.isFinite {
                currentTime = seconds
            }
        }
        if duration == 0, let item = player.currentItem {
            let seconds = item.duration.seconds
            if seconds.isFinite, seconds > 0 {
                duration = seconds
            }
        }
    }

    private func timeText(_ seconds: Double) -> String {
        let total = max(0, Int(seconds.rounded()))
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    /// Pauses, drops the player, deletes the share copy this view
    /// owns and releases the lease, deleting the temporary file
    /// when no view holds it.
    private func tearDown() {
        player?.pause()
        if let player {
            InlineVideoPlayback.shared.release(player)
        }
        rateObservation?.invalidate()
        rateObservation = nil
        player = nil
        lease?.release()
        lease = nil
        isPlaying = false
        if let shareURL {
            removeAttachmentTempFile(shareURL)
        }
        shareURL = nil
    }
}
