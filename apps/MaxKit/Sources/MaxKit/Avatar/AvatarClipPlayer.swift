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

#if os(macOS)
/// An `AVPlayerLayer` without playback controls, filling its frame.
struct AvatarPlayerLayerView: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        let layer = AVPlayerLayer(player: player)
        layer.videoGravity = .resizeAspectFill
        view.layer = layer
        view.wantsLayer = true
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        (view.layer as? AVPlayerLayer)?.player = player
    }
}
#else
/// An `AVPlayerLayer` without playback controls, filling its frame.
struct AvatarPlayerLayerView: UIViewRepresentable {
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
        view.playerLayer.videoGravity = .resizeAspectFill
        view.playerLayer.player = player
        return view
    }

    func updateUIView(_ view: PlayerView, context: Context) {
        view.playerLayer.player = player
    }
}
#endif
