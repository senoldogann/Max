import AVFoundation
import SwiftUI

/// Companion and empty-state mascot clips bundled alongside the 15 core states.
public enum AvatarCompanionClip: String, CaseIterable, Sendable {
    case composerPeek = "composer_peek"
    case composerWalk = "composer_walk"
    case emptyWonder = "empty_wonder"

    public var clipName: String { "\(rawValue)-alpha" }

    public var url: URL {
        guard let url = Bundle.module.url(forResource: clipName, withExtension: "mov") else {
            preconditionFailure("MaxKit is missing companion clip \(clipName).mov")
        }
        return url
    }
}

@MainActor
final class AvatarCompanionPlayers {
    static let shared = AvatarCompanionPlayers()

    private struct Entry {
        let player: AVQueuePlayer
        let looper: AVPlayerLooper
        var viewers: Int
    }

    private var entries: [AvatarCompanionClip: Entry] = [:]

    func acquire(_ clip: AvatarCompanionClip) -> AVQueuePlayer {
        if var existing = entries[clip] {
            existing.viewers += 1
            entries[clip] = existing
            existing.player.play()
            return existing.player
        }
        let item = AVPlayerItem(url: clip.url)
        let player = AVQueuePlayer()
        player.isMuted = true
        player.preventsDisplaySleepDuringVideoPlayback = false
        let looper = AVPlayerLooper(player: player, templateItem: item)
        entries[clip] = Entry(player: player, looper: looper, viewers: 1)
        player.play()
        return player
    }

    func release(_ clip: AvatarCompanionClip) {
        guard var existing = entries[clip] else { return }
        existing.viewers = max(0, existing.viewers - 1)
        entries[clip] = existing
        if existing.viewers == 0 { existing.player.pause() }
    }
}

/// Plays a looping transparent companion clip, respecting Reduce Motion and scene phase.
struct AvatarCompanionClipView: View {
    let clip: AvatarCompanionClip
    let size: CGFloat
    let scale: CGFloat

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase
    @State private var player: AVQueuePlayer?
    @State private var isReady = false
    @State private var lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled

    private var playsVideo: Bool {
        avatarPlaysVideo(
            AvatarPlaybackConditions(
                sceneIsActive: scenePhase == .active,
                reduceMotion: reduceMotion,
                lowPowerMode: lowPowerMode,
                windowIsVisible: true,
                idleHasSettled: false
            )
        )
    }

    init(clip: AvatarCompanionClip, size: CGFloat, scale: CGFloat = 1.45) {
        self.clip = clip
        self.size = size
        self.scale = scale
    }

    var body: some View {
        ZStack {
            if let player, playsVideo {
                AvatarPlayerLayerView(player: player) { ready in
                    if ready { isReady = true }
                }
                .frame(width: size * scale, height: size * scale)
                .opacity(isReady ? 1 : 0)
                .animation(.easeInOut(duration: 0.2), value: isReady)
            }
            if !playsVideo || !isReady {
                AvatarStill.image
                    .resizable()
                    .scaledToFit()
                    .frame(width: size * 1.35, height: size * 1.35)
            }
        }
        .frame(width: size, height: size)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .task(id: "\(clip.rawValue)-\(playsVideo)") {
            guard playsVideo else { releasePlayer(); return }
            let next = AvatarCompanionPlayers.shared.acquire(clip)
            if player !== next { isReady = false; player = next }
        }
        .onDisappear { releasePlayer() }
        .onReceive(
            NotificationCenter.default.publisher(for: Notification.Name.NSProcessInfoPowerStateDidChange)
        ) { _ in
            lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
        }
    }

    private func releasePlayer() {
        guard player != nil else { return }
        AvatarCompanionPlayers.shared.release(clip)
        player = nil
        isReady = false
    }
}
