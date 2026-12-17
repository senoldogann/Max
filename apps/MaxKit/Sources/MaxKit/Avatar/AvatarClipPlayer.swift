import AVFoundation
import SwiftUI

/// Plays one state's clip: looped for continuous states, once for reactions.
@MainActor
final class AvatarClipPlayer {
    let player: AVQueuePlayer
    /// The item whose end marks a reaction as finished; nil for looping clips.
    let oneShotItem: AVPlayerItem?
    private let looper: AVPlayerLooper?

    init(state: AvatarState) {
        let item = AVPlayerItem(url: AvatarMedia.clipURL(for: state))
        let player = AVQueuePlayer()
        player.isMuted = true
        player.preventsDisplaySleepDuringVideoPlayback = false
        if state.loops {
            looper = AVPlayerLooper(player: player, templateItem: item)
            oneShotItem = nil
        } else {
            player.actionAtItemEnd = .pause
            player.insert(item, after: nil)
            looper = nil
            oneShotItem = item
        }
        self.player = player
    }
}

/// The looping clips the avatars on screen share: one player per state.
///
/// Every tab's chrome has its own avatar, and a tab switch makes one disappear and the next
/// appear. Sharing the player means a switch only pauses and resumes it, instead of building
/// a new player and loading its clip each time; one player can feed every layer that shows
/// it. The last view to stop showing a loop pauses it and keeps it for the next view; it is
/// dropped once another state starts. A reaction plays once for the view that asked for it,
/// so it is never shared: each view gets its own and drops it when it goes.
@MainActor
final class AvatarClipPlayers {
    static let shared = AvatarClipPlayers()

    private struct Entry {
        let clip: AvatarClipPlayer
        var viewers: Int
    }

    private var loops: [AvatarState: Entry] = [:]

    /// The clip for one more view showing `state`, playing.
    func acquire(_ state: AvatarState) -> AvatarClipPlayer {
        guard state.loops else {
            let clip = AvatarClipPlayer(state: state)
            clip.player.play()
            return clip
        }
        let entry = loops[state] ?? Entry(clip: AvatarClipPlayer(state: state), viewers: 0)
        if entry.viewers == 0 {
            loops = loops.filter { $0.key == state || $0.value.viewers > 0 }
        }
        loops[state] = Entry(clip: entry.clip, viewers: entry.viewers + 1)
        entry.clip.player.play()
        return entry.clip
    }

    /// One view stopped showing `state`'s clip.
    func release(_ clip: AvatarClipPlayer, state: AvatarState) {
        guard state.loops, let entry = loops[state], entry.clip === clip else {
            clip.player.pause()
            return
        }
        let viewers = max(0, entry.viewers - 1)
        loops[state] = Entry(clip: entry.clip, viewers: viewers)
        if viewers == 0 {
            clip.player.pause()
        }
    }
}

/// The player layer settings every avatar clip needs: BGRA output so the clip's alpha
/// survives decoding, aspect-fit so the whole frame shows, and no backdrop of its own.
@MainActor
func configureAvatarPlayerLayer(_ layer: AVPlayerLayer, player: AVPlayer) {
    layer.pixelBufferAttributes = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
    layer.videoGravity = .resizeAspect
    layer.backgroundColor = nil
    layer.isOpaque = false
    layer.player = player
}

/// Reports when a player layer has its first frame, so the still under it can go.
@MainActor
final class AvatarLayerReadiness {
    var onReady: (Bool) -> Void
    private var observation: NSKeyValueObservation?

    init(onReady: @escaping (Bool) -> Void) {
        self.onReady = onReady
    }

    func observe(_ layer: AVPlayerLayer) {
        observation = layer.observe(\.isReadyForDisplay, options: [.initial, .new]) { [weak self] layer, _ in
            let ready = layer.isReadyForDisplay
            Task { @MainActor in self?.onReady(ready) }
        }
    }
}

#if os(macOS)
/// A transparent `AVPlayerLayer` without playback controls, fitting its frame.
struct AvatarPlayerLayerView: NSViewRepresentable {
    let player: AVPlayer
    let onReady: (Bool) -> Void

    func makeCoordinator() -> AvatarLayerReadiness {
        AvatarLayerReadiness(onReady: onReady)
    }

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        let layer = AVPlayerLayer()
        configureAvatarPlayerLayer(layer, player: player)
        view.layer = layer
        view.wantsLayer = true
        context.coordinator.observe(layer)
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        context.coordinator.onReady = onReady
        (view.layer as? AVPlayerLayer)?.player = player
    }
}
#else
/// A transparent `AVPlayerLayer` without playback controls, fitting its frame.
struct AvatarPlayerLayerView: UIViewRepresentable {
    let player: AVPlayer
    let onReady: (Bool) -> Void

    final class PlayerView: UIView {
        override static var layerClass: AnyClass { AVPlayerLayer.self }

        var playerLayer: AVPlayerLayer {
            guard let layer = layer as? AVPlayerLayer else {
                preconditionFailure("PlayerView.layerClass must be AVPlayerLayer")
            }
            return layer
        }
    }

    func makeCoordinator() -> AvatarLayerReadiness {
        AvatarLayerReadiness(onReady: onReady)
    }

    func makeUIView(context: Context) -> PlayerView {
        let view = PlayerView()
        view.isOpaque = false
        view.backgroundColor = .clear
        view.isUserInteractionEnabled = false
        configureAvatarPlayerLayer(view.playerLayer, player: player)
        context.coordinator.observe(view.playerLayer)
        return view
    }

    func updateUIView(_ view: PlayerView, context: Context) {
        context.coordinator.onReady = onReady
        view.playerLayer.player = player
    }
}
#endif

#if os(macOS)
/// Reports whether the window holding the avatar is visible at all.
///
/// A minimized or fully occluded Mac window keeps an active scene phase, so
/// without this the clip kept decoding where nobody could see it (task 793).
struct AvatarWindowVisibility: NSViewRepresentable {
    let onChange: (Bool) -> Void

    final class VisibilityView: NSView {
        var onChange: ((Bool) -> Void)?
        // Read from the nonisolated deinit, which runs once with no other access.
        private nonisolated(unsafe) var observation: NSObjectProtocol?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let observation {
                NotificationCenter.default.removeObserver(observation)
                self.observation = nil
            }
            guard let window else { return }
            report(window)
            observation = NotificationCenter.default.addObserver(
                forName: NSWindow.didChangeOcclusionStateNotification,
                object: window,
                queue: .main
            ) { [weak self] _ in
                guard let self, let window = self.window else { return }
                self.report(window)
            }
        }

        private func report(_ window: NSWindow) {
            onChange?(window.occlusionState.contains(.visible))
        }

        deinit {
            if let observation {
                NotificationCenter.default.removeObserver(observation)
            }
        }
    }

    func makeNSView(context: Context) -> VisibilityView {
        let view = VisibilityView()
        view.onChange = onChange
        return view
    }

    func updateNSView(_ view: VisibilityView, context: Context) {
        view.onChange = onChange
    }
}
#endif
