import AVFoundation
import SwiftUI
#if os(iOS)
    import UIKit
#else
    import AppKit
#endif

/// Which inline video is playing, so starting one pauses the rest:
/// a transcript of videos never plays two at once. The viewer
/// claims the same slot, which pauses the bubble it expanded from.
@MainActor
final class InlineVideoPlayback {
    static let shared = InlineVideoPlayback()
    private weak var current: AVPlayer?

    func claim(_ player: AVPlayer) {
        if let current, current !== player { current.pause() }
        current = player
    }

    func release(_ player: AVPlayer) {
        if current === player { current = nil }
    }

    /// Claims the slot whenever `player` starts, and reports every
    /// rate change so the view's play/pause glyph follows a pause
    /// another video caused. The caller keeps the observation for
    /// the player's lifetime.
    func watch(
        _ player: AVPlayer, onRateChange: (@MainActor (Bool) -> Void)? = nil
    ) -> NSKeyValueObservation {
        player.observe(\.rate, options: [.new]) { player, _ in
            let isPlaying = player.rate > 0
            Task { @MainActor in
                if isPlaying {
                    InlineVideoPlayback.shared.claim(player)
                }
                onRateChange?(isPlaying)
            }
        }
    }
}

/// The shared audio session while a video plays, iPhone only: the
/// default category is muted by the silent switch and dictation
/// leaves the session in the record category, which cannot play,
/// so a tapped video takes it over as playback — the
/// `ReplyAudioSession` pattern, with the movie mode. Nothing
/// deactivates it: dictation and replies set their own category,
/// and deactivating could cut a video that just claimed the slot.
enum VideoAudioSession {
    @MainActor
    static func activatePlayback() {
        #if os(iOS)
            let session = AVAudioSession.sharedInstance()
            try? session.setCategory(.playback, mode: .moviePlayback)
            try? session.setActive(true)
        #endif
    }
}

/// One full-screen video presentation: the attachment, where the
/// inline player had reached so expanding continues there, and
/// whether the bubble's last download failed, so the viewer's
/// first load retries past the loader's failure memory.
struct VideoViewerRequest: Identifiable {
    let attachment: ChatAttachment
    let startTime: Double
    let forceRefresh: Bool
    var id: String { attachment.id }
}

/// A bare `AVPlayerLayer` with no controls of its own, for the
/// bubble and the viewer. SwiftUI's `VideoPlayer` brings AVKit's
/// fullscreen control, which cannot be hidden, and its fullscreen
/// presentation disappears the view under it — tearing the player
/// down mid-playback. These views draw their own controls, so
/// the layer takes no touches and never presents anything.
#if os(macOS)
    struct VideoPlayerLayerView: NSViewRepresentable {
        let player: AVPlayer

        final class PlayerView: NSView {
            override func hitTest(_ point: NSPoint) -> NSView? { nil }
        }

        func makeNSView(context: Context) -> PlayerView {
            let view = PlayerView()
            let layer = AVPlayerLayer(player: player)
            layer.videoGravity = .resizeAspect
            layer.backgroundColor = NSColor.black.cgColor
            view.layer = layer
            view.wantsLayer = true
            return view
        }

        func updateNSView(_ view: PlayerView, context: Context) {
            (view.layer as? AVPlayerLayer)?.player = player
        }
    }
#else
    struct VideoPlayerLayerView: UIViewRepresentable {
        let player: AVPlayer

        final class PlayerView: UIView {
            override static var layerClass: AnyClass { AVPlayerLayer.self }

            var playerLayer: AVPlayerLayer {
                guard let layer = layer as? AVPlayerLayer else {
                    preconditionFailure("PlayerView.layerClass must be AVPlayerLayer")
                }
                return layer
            }
        }

        func makeUIView(context: Context) -> PlayerView {
            let view = PlayerView()
            view.isOpaque = true
            view.backgroundColor = .black
            view.isUserInteractionEnabled = false
            view.playerLayer.videoGravity = .resizeAspect
            view.playerLayer.player = player
            return view
        }

        func updateUIView(_ view: PlayerView, context: Context) {
            view.playerLayer.player = player
        }
    }
#endif

/// The play or pause glyph in its dark circle, as the bubble and
/// the viewer draw it. There is no pause icon asset, so the pause
/// bars are drawn.
struct VideoPlayPauseCircle: View {
    let isPlaying: Bool

    var body: some View {
        Group {
            if isPlaying {
                HStack(spacing: 4) {
                    ForEach(0..<2, id: \.self) { _ in
                        RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                            .frame(width: 4, height: 16)
                    }
                }
            } else {
                MaxIcon.play.view(size: 20)
            }
        }
        .foregroundStyle(MaxTheme.ColorToken.cardText.color)
        .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
        .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
    }
}

/// One video attachment in a bubble: a placeholder at the image
/// card's size and radius — the cached poster when the loader has
/// one, otherwise the video glyph, name and size on
/// `surfaceMuted` — with a play circle over it. Appearing never
/// downloads: a transcript scrolling past videos must not fetch
/// them all for posters. The tap downloads through the loader and
/// plays inline; expand opens the full-screen player, which asks
/// the loader again and gets the cached file. A video that cannot
/// be had keeps the placeholder — never error text in the
/// bubble — and the next tap retries past the failure memory.
/// The file is the loader's cache, shared with the viewer: this
/// view never deletes it. Going away only pauses and drops the
/// player, so returning draws the placeholder (now with the
/// cached poster) and a tap plays from the cache.
struct MessageVideoAttachment: View {
    let attachment: ChatAttachment
    let loader: AttachmentLoader?
    /// Whether the full-screen player is up for this attachment:
    /// presenting it disappears this view on iOS, and that
    /// disappearance must not drop the inline player.
    let isExpanded: Bool
    let onExpand: (Double, Bool) -> Void

    @State private var poster: CGImage?
    @State private var posterAttachmentID: String?
    @State private var player: AVPlayer?
    @State private var rateObservation: NSKeyValueObservation?
    @State private var isPlaying = false
    @State private var isLoadingFile = false
    @State private var hasFailed = false
    @State private var playAttempt = 0

    var body: some View {
        ZStack(alignment: .topTrailing) {
            surface
            LiveExpandButton {
                player?.pause()
                onExpand(player?.currentTime().seconds ?? 0, hasFailed)
            }
            .accessibilityIdentifier("chat-video-expand")
            .padding(8)
        }
        .frame(width: width, height: height)
        .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous))
        .task(id: loadKey) { await loadPoster() }
        .task(id: playAttempt) { if playAttempt > 0 { await play() } }
        .onDisappear { tearDown() }
    }

    @ViewBuilder
    private var surface: some View {
        if let player {
            Button {
                togglePlayback(player)
            } label: {
                ZStack {
                    VideoPlayerLayerView(player: player)
                    if !isPlaying { VideoPlayPauseCircle(isPlaying: false) }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.maxPlain)
            .accessibilityLabel(Text(verbatim: spokenLabel))
            .accessibilityIdentifier("chat-message-video-player")
            .onReceive(
                NotificationCenter.default.publisher(
                    for: AVPlayerItem.didPlayToEndTimeNotification,
                    object: player.currentItem
                )
            ) { _ in
                // Back to the first frame, ready to play again.
                player.pause()
                player.seek(to: .zero)
            }
        } else {
            Button { playAttempt += 1 } label: { placeholderSurface }
            .buttonStyle(.maxPlain)
            .disabled(isLoadingFile)
            .accessibilityLabel(Text(verbatim: spokenLabel))
            .accessibilityIdentifier("chat-message-video")
        }
    }

    /// The cached poster under a play circle, or the placeholder:
    /// video glyph, name and size on `surfaceMuted`, as an image
    /// that cannot be had draws. Loading swaps the play circle
    /// for a spinner.
    private var placeholderSurface: some View {
        RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
            .overlay {
                if let poster {
                    Image(decorative: poster, scale: 1)
                        .resizable()
                        .scaledToFill()
                }
            }
            .overlay {
                VStack(spacing: 8) {
                    if isLoadingFile {
                        ProgressView()
                    } else if poster != nil {
                        VideoPlayPauseCircle(isPlaying: false)
                    } else {
                        MaxIcon.video.view(size: MaxIcon.renderedSize)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        VideoPlayPauseCircle(isPlaying: false)
                    }
                    if poster == nil { placeholderCaption }
                }
                .accessibilityHidden(true)
            }
            .contentShape(
                RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
            )
    }

    private var placeholderCaption: some View {
        VStack(spacing: 2) {
            if !attachment.name.isEmpty {
                Text(verbatim: attachment.name)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            Text(verbatim: attachmentSizeText(attachment.byteSize))
                .lineLimit(1)
        }
        .font(MaxTheme.TextStyle.caption.font)
        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
        .padding(.horizontal, 12)
    }

    private var width: CGFloat {
        #if os(macOS)
            240
        #else
            160
        #endif
    }

    /// The video's aspect, clamped as an image's is: the wire's
    /// dimensions, else the cached poster's, so a vertical video
    /// the wire did not measure keeps its shape instead of
    /// jumping to 16:9 and cropping; 16:9 until either says.
    private var height: CGFloat {
        let aspect: CGFloat
        if let pixelWidth = attachment.width, let pixelHeight = attachment.height,
            pixelWidth > 0, pixelHeight > 0
        {
            aspect = CGFloat(pixelWidth) / CGFloat(pixelHeight)
        } else if let poster, poster.width > 0, poster.height > 0 {
            aspect = CGFloat(poster.width) / CGFloat(poster.height)
        } else {
            aspect = 16 / 9
        }
        return width / min(max(aspect, 0.6), 2.4)
    }

    private var spokenLabel: String {
        let action =
            isPlaying
            ? String(localized: "Pause video", table: "Chat", bundle: .module)
            : String(localized: "Play video", table: "Chat", bundle: .module)
        return attachment.name.isEmpty ? action : "\(action), \(attachment.name)"
    }

    /// Reloads the cached poster when the attachment or the
    /// engine's capability changes, as the image thumbnail does.
    private var loadKey: String { "\(attachment.id)|\(loader?.isAvailable == true)" }

    /// The poster only when the loader already has it cached from
    /// an earlier download; appearing never fetches the clip.
    private func loadPoster() async {
        // A reappearing bubble keeps its poster (and aspect)
        // while the cache answers; another attachment's does not.
        if posterAttachmentID != attachment.id {
            poster = nil
            posterAttachmentID = attachment.id
        }
        guard let loader,
            let cached = await loader.cachedVideoPoster(id: attachment.id)
        else { return }
        poster = cached
    }

    /// Downloads the clip and starts playing it; a tap after a
    /// failure forces past the failure memory, and a failure
    /// leaves the placeholder up for the next tap to retry.
    private func play() async {
        guard !isLoadingFile, player == nil, let loader else { return }
        isLoadingFile = true
        defer { isLoadingFile = false }
        guard
            let url = await loader.videoFile(
                id: attachment.id, name: attachment.name, forceRefresh: hasFailed
            )
        else {
            if !Task.isCancelled { hasFailed = true }
            return
        }
        hasFailed = false
        // Gone while loading: the file is the loader's cache and
        // stays for the next tap; only the player is skipped,
        // because `onDisappear` already ran.
        guard !Task.isCancelled else { return }
        let player = AVPlayer(url: url)
        self.player = player
        rateObservation = InlineVideoPlayback.shared.watch(player) { isPlaying = $0 }
        VideoAudioSession.activatePlayback()
        InlineVideoPlayback.shared.claim(player)
        player.play()
        // The download cached a poster: pick it up so the
        // placeholder after this player goes has its true aspect.
        if poster == nil { poster = await loader.cachedVideoPoster(id: attachment.id) }
    }

    private func togglePlayback(_ player: AVPlayer) {
        if isPlaying {
            player.pause()
        } else {
            VideoAudioSession.activatePlayback()
            InlineVideoPlayback.shared.claim(player)
            player.play()
        }
    }

    /// Pauses and drops the player when the bubble goes; the file
    /// is the loader's cache and is never deleted here.
    /// Presenting the full-screen player also disappears this
    /// view on iOS; that disappearance only pauses, so the player
    /// survives for the return.
    private func tearDown() {
        player?.pause()
        guard !isExpanded else { return }
        if let player { InlineVideoPlayback.shared.release(player) }
        rateObservation?.invalidate()
        rateObservation = nil
        player = nil
        isPlaying = false
    }
}
