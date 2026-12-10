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
